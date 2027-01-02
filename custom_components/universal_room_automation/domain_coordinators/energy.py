"""Energy Coordinator — manages battery, pool, EV, TOU optimization, solar awareness.

Sub-Cycle E1: TOU Engine + Battery Strategy
Sub-Cycle E2: Pool + EV + Smart Plugs
Priority 40 (higher than HVAC at 30, lower than Safety at 100).
"""

from __future__ import annotations

import asyncio
import collections
import logging
from typing import Any, NamedTuple

from homeassistant.core import HassJob, HomeAssistant, callback
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.event import async_track_time_interval
try:
    # v5.17.3 D1 — optional import so bootstrap-stubbed test modules that
    # predate the at-boundary listener stay green.
    from homeassistant.helpers.event import async_track_point_in_time
except ImportError:  # pragma: no cover — test-only fallback
    async_track_point_in_time = None  # type: ignore[assignment]

# v5.17.3 review B1 — one-shot WARNING on runtime absence of
# async_track_point_in_time (would indicate a real HA API change,
# not just a test-bootstrap stub). Module-level flag so we log once
# per process regardless of how many arm attempts happen.
_ATP_ABSENCE_WARNED: bool = False

from .base import (
    BaseCoordinator,
    CoordinatorAction,
    Intent,
    ServiceCallAction,
    Severity,
)
from .energy_battery import BatteryStrategy
from .energy_billing import CostTracker
from .energy_circuits import GeneratorMonitor, SPANCircuitMonitor
from .energy_forecast import AccuracyTracker, DailyEnergyPredictor, RoomPowerProfile, get_time_bin
from .energy_pool import EVChargerController, PoolOptimizer, SmartPlugController
from ..const import DOMAIN as _DOMAIN  # v4.2.5: Module-level for lambda closures
from .energy_const import (
    ENVOY_TODAY_LIFETIME_RATIO_MAX,
    EC_STOP_CYCLE_WAIT_S,
    EC_STOP_SAVE_TIMEOUT_S,
    CONF_ENERGY_ARBITRAGE_ENABLED,
    CONF_ENERGY_ARBITRAGE_SOC_TARGET,
    CONF_ENERGY_BATTERY_CAPACITY_ENTITY,
    CONF_ENERGY_BATTERY_POWER_ENTITY,
    CONF_ENERGY_BATTERY_SOC_ENTITY,
    CONF_ENERGY_CHARGE_FROM_GRID_ENTITY,
    CONF_ENERGY_CLOUD_BATTERY_SOC_FALLBACK_ENTITY,
    CONF_ENERGY_CLOUD_LAST_SUCCESS_ENTITY,
    CONF_ENERGY_STREAM_BATTERY_SOC_ENTITY,
    CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S,
    CONF_ENERGY_STREAM_COWITNESS_ENTITY,
    CONF_ENERGY_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY,
    CONF_ENERGY_CLOUD_RESERVE_ORACLE_ENTITY,
    CONF_ENERGY_CLOUD_STORAGE_MODE_ORACLE_ENTITY,
    CONF_ENERGY_CONSTRAINT_COAST_OFFSET,
    CONF_ENERGY_CONSTRAINT_PRECOOL_OFFSET,
    CONF_ENERGY_CONSTRAINT_PREHEAT_OFFSET,
    CONF_ENERGY_CONSTRAINT_SHED_OFFSET,
    CONF_ENERGY_CONSUMPTION_TODAY_ENTITY,
    CONF_ENERGY_EXCESS_SOLAR_ENABLED,
    CONF_ENERGY_EXCESS_SOLAR_KWH,
    CONF_ENERGY_EXCESS_SOLAR_SOC,
    CONF_ENERGY_GRID_IMPORT_CAP_ENABLED,
    CONF_ENERGY_GRID_IMPORT_CAP_KW,
    CONF_ENERGY_GRID_ENABLED_ENTITY,
    CONF_ENERGY_GRID_ENTITY,
    CONF_ENERGY_LIFETIME_BATTERY_CHARGED_ENTITY,
    CONF_ENERGY_LIFETIME_BATTERY_DISCHARGED_ENTITY,
    CONF_ENERGY_LIFETIME_CONSUMPTION_ENTITY,
    CONF_ENERGY_LIFETIME_NET_EXPORT_ENTITY,
    CONF_ENERGY_LIFETIME_NET_IMPORT_ENTITY,
    CONF_ENERGY_LIFETIME_PRODUCTION_ENTITY,
    ENERGY_STATE_KEY_PRODUCTION_SNAPSHOT_ENTITY,
    LIFETIME_PRODUCTION_MAX_DROP_FRACTION,
    CONF_ENERGY_LOAD_SHEDDING_ENABLED,
    CONF_ENERGY_LOAD_SHEDDING_MODE,
    CONF_ENERGY_LOAD_SHEDDING_SUSTAINED_MINUTES,
    CONF_ENERGY_LOAD_SHEDDING_THRESHOLD,
    CONF_ENERGY_NET_POWER_ENTITY,
    CONF_ENERGY_OFFPEAK_DRAIN_EXCELLENT,
    CONF_ENERGY_OFFPEAK_DRAIN_GOOD,
    CONF_ENERGY_OFFPEAK_DRAIN_MODERATE,
    CONF_ENERGY_OFFPEAK_DRAIN_POOR,
    CONF_ENERGY_PREHEAT_TEMP_THRESHOLD,
    CONF_ENERGY_RESERVE_SOC_ENTITY,
    CONF_ENERGY_SOLAR_ENTITY,
    CONF_ENERGY_SOLCAST_REMAINING_ENTITY,
    CONF_ENERGY_SOLCAST_TODAY_ENTITY,
    CONF_ENERGY_SOLCAST_TOMORROW_ENTITY,
    CONF_ENERGY_STORAGE_MODE_ENTITY,
    CONF_ENERGY_WEATHER_ENTITY,
    DEFAULT_ARBITRAGE_SOC_TARGET,
    DEFAULT_CONSTRAINT_COAST_OFFSET,
    DEFAULT_CONSTRAINT_PRECOOL_OFFSET,
    DEFAULT_CONSTRAINT_PREHEAT_OFFSET,
    DEFAULT_CONSTRAINT_SHED_OFFSET,
    DEFAULT_DECISION_INTERVAL_MINUTES,
    TOU_BOUNDARY_TICK_DELAY_S,
    DEFAULT_EXCESS_SOLAR_KWH_THRESHOLD,
    DEFAULT_GRID_IMPORT_CAP_HYSTERESIS_KW,
    DEFAULT_GRID_IMPORT_CAP_KW,
    DEFAULT_EXCESS_SOLAR_SOC_THRESHOLD,
    DEFAULT_LOAD_SHEDDING_SUSTAINED_MINUTES,
    DEFAULT_LOAD_SHEDDING_THRESHOLD_KW,
    DEFAULT_OFFPEAK_DRAIN_EXCELLENT,
    DEFAULT_OFFPEAK_DRAIN_GOOD,
    DEFAULT_OFFPEAK_DRAIN_MODERATE,
    DEFAULT_OFFPEAK_DRAIN_POOR,
    DEFAULT_PREHEAT_TEMP_THRESHOLD,
    DEFAULT_RESERVE_SOC,
    EVSE_CHARGING_POWER_THRESHOLD,
    LOAD_SHEDDING_AUTO_MIN_DAYS,
    LOAD_SHEDDING_AUTO_PERCENTILE,
    LOAD_SHEDDING_MODE_AUTO,
    LOAD_SHEDDING_MODE_FIXED,
    LOAD_SHEDDING_PRIORITY,
)
from .energy_tou import TOURateEngine, above_bottom_rate, season_at
# EC-RESERVE-WRITE-GOVERNOR-1: the reserve_write row's `status` vocabulary
# is the HVAC typed outcome (stdlib-only module, no import cycle). Imported,
# never re-typed — `test_reserve_row_status_uses_hvac_writestatus` pins
# identity.
from .hvac_strategy import WriteStatus
from .signals import (
    SIGNAL_OPTIMIZER_INTENT,
    SIGNAL_OPTIMIZER_INTENT_VETO,
    SIGNAL_SAFETY_HAZARD,
)

_LOGGER = logging.getLogger(__name__)


def _r(v, nd: int = 1):
    """Round a possibly-None float (forecast attrs)."""
    return None if v is None else round(float(v), nd)


class ServiceDispatchResult(NamedTuple):
    """B2 — outcome of one `_execute_service_action` call."""

    ok: bool
    exc_type: str | None
    translation_key: str | None


def _anchor_moves(coord: Any, old: Any, new: Any) -> bool:
    """EC reserve oracle phase 2: does a commanded-ledger stamp ``old ->
    new`` move `_last_reserve_level_at`? Module-level and never raises, so
    the VALUE stamp beside it can never be skipped (an object bound to the
    overlay without `_ledger_anchor_moves`, e.g. a shim, or any error,
    degrades to the pre-cycle rule `old != new`)."""
    try:
        fn = getattr(coord, "_ledger_anchor_moves", None)
        if fn is not None:
            return bool(fn(old, new))
    except Exception:  # noqa: BLE001
        pass
    return old != new


def _latch_tou_period(battery: Any, now: Any) -> str | None:
    """Review B HIGH: TOU period for the arbitrage-latch identity, read from
    the battery's own TOU engine. None when unavailable (never raises)."""
    tou = getattr(battery, "_tou", None)
    if tou is None:
        return None
    try:
        p = tou.get_current_period(now)
    except Exception:  # noqa: BLE001
        return None
    return p if isinstance(p, str) else None


def _dt_util_utcnow():
    """UTC now via HA's dt_util (EC-DEGRADED-DATA-POLICY-1 D2b stamp)."""
    from homeassistant.util import dt as dt_util
    return dt_util.utcnow()


class _DPSkip(Exception):
    """B2c-1 fix-up item 6: sentinel used inside the DP tick try/except to
    short-circuit out of the DP-eval branch when the night-window gate
    (off_peak-only) is closed. Distinct from generic Exception so the
    broad `except Exception` swallow doesn't emit a spurious debug log
    on the (frequent) gate-closed path."""


def _parse_stream_max_age_s(raw: Any) -> int | None:
    """EC-SOURCE-FAILOVER D1.2 — option value → int seconds or None.

    None / "" / unparseable / <= 0 → None (the rung-1 default, mode "b").
    """
    if raw is None or raw == "":
        return None
    try:
        val = int(float(raw))
    except (TypeError, ValueError):
        return None
    return val if val > 0 else None


def _charger_only_backstop_drop(coord: Any, service: str, target: Any) -> str | None:
    """WIGTON-EVSE-EVIQO-1 backstop (plan §3 Table B) for
    `EnergyCoordinator._execute_service_action`.

    Returns the drop reason, or None to dispatch. Filters COMMAND services by
    TARGET entity only: service reads (weather.get_forecasts,
    calendar.get_events) are not routed through `_execute_service_action`
    and carry no configured EVSE / battery target, so they are never
    dropped. Reads the coordinator flags through getattr with the
    pre-cycle defaults, so a coordinator built without
    `_apply_charger_only_profile` dispatches exactly as before.
    """
    if not target or not isinstance(target, str):
        return None
    if getattr(coord, "_rate_plan_none", False) is True:
        if target in _evse_command_targets(coord):
            return "rate_plan_none"
    if getattr(coord, "_battery_configured", True) is False:
        if target in _battery_command_targets(coord):
            return "battery_not_configured"
    return None


def _dp_actuation_permitted(coord: Any) -> bool:
    """WIGTON-EVSE-EVIQO-1 Table B: drain precedence's raw EVSE service calls
    (they bypass `_execute_service_action`) need a battery AND a rate plan.
    getattr defaults = pre-cycle behaviour for coordinators / test shells
    built without `_apply_charger_only_profile`."""
    return (
        getattr(coord, "_battery_configured", True) is not False
        and getattr(coord, "_rate_plan_none", False) is not True
    )


def _evse_command_targets(coord: Any) -> set[str]:
    """Every configured EVSE switch / current-limit entity and smart plug.

    The pool speed entity is NOT here: its rate-driven owner
    (PoolOptimizer.determine_actions) is gated at the owner; the backstop is
    the EVSE guarantee of INV-2(a) only.
    """
    out: set[str] = set()
    try:
        for _cfg in (getattr(getattr(coord, "_ev", None), "_evse", {}) or {}).values():
            for _role in ("switch", "current_limit"):
                _eid = _cfg.get(_role)
                if _eid:
                    out.add(_eid)
    except Exception:  # noqa: BLE001
        pass
    try:
        out.update(getattr(getattr(coord, "_smart_plugs", None), "_plugs", []) or [])
    except Exception:  # noqa: BLE001
        pass
    return out


def _battery_command_targets(coord: Any) -> set[str]:
    """The battery write entities (storage mode, reserve, grid enabled,
    grid-charge) from the strategy's entity map."""
    out: set[str] = set()
    try:
        _ents = getattr(getattr(coord, "_battery", None), "_entities", {}) or {}
        for _k in ("storage_mode", "reserve_soc_number", "grid_enabled",
                   "charge_from_grid",
                   # cloud write-failover targets (`_cloud_write_target`)
                   "cloud_reserve_oracle", "cloud_charge_from_grid_oracle",
                   "cloud_storage_mode_oracle"):
            _eid = _ents.get(_k)
            if _eid:
                out.add(_eid)
    except Exception:  # noqa: BLE001
        pass
    return out


class EnergyCoordinator(BaseCoordinator):
    """Energy domain coordinator — TOU awareness, battery optimization, solar forecasting.

    Priority: 40 (above Comfort/HVAC at 20-30, below Safety at 100)
    Owns: Battery (Enphase), Pool (future E2), EVSEs (future E2), SPAN (future E3)
    Publishes: SIGNAL_ENERGY_CONSTRAINT (future E6) for HVAC coordinator
    """

    def __init__(
        self,
        hass: HomeAssistant,
        reserve_soc: int = DEFAULT_RESERVE_SOC,
        decision_interval: int = DEFAULT_DECISION_INTERVAL_MINUTES,
        entity_config: dict[str, str] | None = None,
        pool_speed_entity: str | None = None,
        evse_config: dict | None = None,
        smart_plug_entities: list[str] | None = None,
        plug_config: dict | None = None,
        solar_classification_mode: str = "automatic",
        custom_solar_thresholds: dict[str, float] | None = None,
        tou_engine: TOURateEngine | None = None,
    ) -> None:
        """Initialize Energy Coordinator."""
        super().__init__(
            hass,
            coordinator_id="energy",
            name="Energy Coordinator",
            priority=40,
        )
        self._decision_interval = decision_interval

        # v4.0.5: Accept pre-loaded TOU engine (async-loaded by __init__.py before EC init).
        # v4.6.8: sync from_json_file fallback removed — single install, always async path.
        if tou_engine is None:
            raise ValueError(
                "EnergyCoordinator requires a pre-loaded TOURateEngine (tou_engine=). "
                "Use TOURateEngine.async_from_json_file() in __init__.py before creating EC."
            )
        self._tou = tou_engine

        # Build off-peak drain targets from config
        ec = entity_config or {}
        # OC Phase 5 Pillar A: keep the raw entity_config map so the
        # sibling-handshake honor logic can resolve the battery-strategy
        # writeable entity ids without re-deriving them through battery /
        # strategy sub-components (which may be None when EC is disabled).
        self._entity_config: dict[str, str] = dict(ec)

        # v4.0.12: Resolved Envoy entity IDs (auto-derived or explicit config).
        # v4.3.1: no production fallback. B1 envoy validation gate (v4.2.29)
        # ensures these are populated when EC is enabled. Values may be None
        # for installs where EC is disabled or envoy validation skipped — all
        # downstream consumers must handle None gracefully via state.get(None)
        # short-circuit at the read site.
        self._entity_lifetime_consumption = ec.get(CONF_ENERGY_LIFETIME_CONSUMPTION_ENTITY)
        self._entity_lifetime_production = ec.get(CONF_ENERGY_LIFETIME_PRODUCTION_ENTITY)
        self._entity_lifetime_net_import = ec.get(CONF_ENERGY_LIFETIME_NET_IMPORT_ENTITY)
        self._entity_lifetime_net_export = ec.get(CONF_ENERGY_LIFETIME_NET_EXPORT_ENTITY)
        self._entity_lifetime_battery_charged = ec.get(CONF_ENERGY_LIFETIME_BATTERY_CHARGED_ENTITY)
        self._entity_lifetime_battery_discharged = ec.get(CONF_ENERGY_LIFETIME_BATTERY_DISCHARGED_ENTITY)
        self._entity_consumption_today = ec.get(CONF_ENERGY_CONSUMPTION_TODAY_ENTITY)
        self._entity_grid_consumption = ec.get(CONF_ENERGY_GRID_ENTITY)

        offpeak_drain_targets = {
            "excellent": ec.get(CONF_ENERGY_OFFPEAK_DRAIN_EXCELLENT, DEFAULT_OFFPEAK_DRAIN_EXCELLENT),
            "good": ec.get(CONF_ENERGY_OFFPEAK_DRAIN_GOOD, DEFAULT_OFFPEAK_DRAIN_GOOD),
            "moderate": ec.get(CONF_ENERGY_OFFPEAK_DRAIN_MODERATE, DEFAULT_OFFPEAK_DRAIN_MODERATE),
            "poor": ec.get(CONF_ENERGY_OFFPEAK_DRAIN_POOR, DEFAULT_OFFPEAK_DRAIN_POOR),
            # 5th quality bucket — OFFPEAK-DRAIN-VERYPOOR-SLIDER-1.
            # Slider default mirrors `poor` (30). The Number entity feeds
            # this key via entry.options; strategy consumer already accepts
            # `very_poor` (energy_battery.py:470, energy.py:8866).
            # REV 4 B (operator 2026-12-02): the very_poor tier is retired;
            # very_poor days use the Poor value (the class still exists).
            "very_poor": ec.get(CONF_ENERGY_OFFPEAK_DRAIN_POOR, DEFAULT_OFFPEAK_DRAIN_POOR),
        }

        # v4.5.0 D1/D2: peak_buffer_target is the new live-tunable; falls
        # back to legacy arbitrage_soc_target during the migration window
        # (the rename migration in __init__.py copies the old key forward).
        # arbitrage_charge_lead_time_min is the new D2 number-box knob;
        # initial seed only — runtime store is RestoreEntity (per the
        # URA mirror pattern, see memory feedback_ura_mirror_pattern.md).
        from .energy_const import (
            CONF_ENERGY_PEAK_BUFFER_TARGET,
            CONF_ENERGY_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
            CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_KW,
            CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_ENABLED,
            CONF_ENERGY_MULTI_DAY_HORIZON_ENABLED,
            CONF_ENERGY_SOLCAST_DAY_3_ENTITY,
            DEFAULT_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
            DEFAULT_PEAK_BUFFER_TARGET,
        )
        peak_buffer_target = int(ec.get(
            CONF_ENERGY_PEAK_BUFFER_TARGET,
            ec.get(CONF_ENERGY_ARBITRAGE_SOC_TARGET, DEFAULT_PEAK_BUFFER_TARGET),
        ))
        lead_time = int(ec.get(
            CONF_ENERGY_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
            DEFAULT_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
        ))
        # v5.5.x cycle (c): NO silent finite default for the guard kW.
        # If the operator never set a value, pass None — BatteryStrategy
        # treats `enabled=True but kw=None` as DISABLED (effective inf).
        # Config-flow cross-field validation normally prevents this
        # combination, but the runtime defence covers hand-edited configs.
        _raw_guard_kw = ec.get(CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_KW)
        if _raw_guard_kw is None:
            grid_import_guard_kw = None
        else:
            try:
                grid_import_guard_kw = float(_raw_guard_kw)
            except (TypeError, ValueError):
                grid_import_guard_kw = None
        # Default OFF — mirrors `CONF_ENERGY_GRID_IMPORT_CAP_ENABLED`
        # convention (no DEFAULT_* const). When False, BatteryStrategy
        # collapses the effective threshold to inf so the guard is inert
        # at every consumption site.
        grid_import_guard_enabled = bool(ec.get(
            CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_ENABLED, False
        ))
        self._battery = BatteryStrategy(
            hass,
            reserve_soc=reserve_soc,
            entity_config=self._build_entity_map(entity_config),
            solar_classification_mode=solar_classification_mode,
            custom_solar_thresholds=custom_solar_thresholds,
            offpeak_drain_targets=offpeak_drain_targets,
            arbitrage_enabled=ec.get(CONF_ENERGY_ARBITRAGE_ENABLED, False),
            arbitrage_soc_target=ec.get(
                CONF_ENERGY_ARBITRAGE_SOC_TARGET, DEFAULT_ARBITRAGE_SOC_TARGET
            ),
            peak_buffer_target=peak_buffer_target,
            arbitrage_charge_lead_time_min=lead_time,
            arbitrage_grid_import_guard_kw=grid_import_guard_kw,
            arbitrage_grid_import_guard_enabled=grid_import_guard_enabled,
            tou_engine=self._tou,  # v4.5.0 D8: charge-window math
            multi_day_horizon_enabled=ec.get(
                CONF_ENERGY_MULTI_DAY_HORIZON_ENABLED, False
            ),
            solcast_day_3_entity=ec.get(CONF_ENERGY_SOLCAST_DAY_3_ENTITY),
            # EC-SOURCE-FAILOVER D1.2: numeric option → typed attr (NOT the
            # entity map, which holds entity ids only).
            stream_max_age_s=_parse_stream_max_age_s(
                ec.get(CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S)
            ),
        )
        # EC B2 fix-up (D-LOW-2): the export-day grid-cap margin is one
        # CONFIGURED decision tick of max-rate charge.
        self._battery._decision_interval_min = int(self._decision_interval)
        # EC strategy revision b1 (R2): seed the need margin from options
        # (rung 3 Number persists to entry.options). The two kill switches
        # are RestoreEntity switches (default ON) — no option seed.
        from .energy_const import CONF_ENERGY_BUFFER_NEED_MARGIN
        self.set_buffer_need_margin(ec.get(CONF_ENERGY_BUFFER_NEED_MARGIN))
        # EC strategy revision build 2: the battery RTE Number seed (rung 3,
        # per home) and the ONE R3b DTG reconciler (entities from the
        # cloud_verification section). The R3b export enable is a
        # RestoreEntity switch (default OFF); every other R3b number is a
        # rung-1 constant (operator parsimony ruling 2026-12-02).
        from .energy_const import (
            CONF_ENERGY_BATTERY_RTE,
            CONF_ENERGY_DTG_ALL_ENTITY_KEYS,
        )
        self.set_battery_rte(ec.get(CONF_ENERGY_BATTERY_RTE))
        # REV 4 B: export floor + peak-guard margin (options, Advanced).
        from .energy_const import (
            CONF_ENERGY_EXPORT_NEED_MARGIN, CONF_ENERGY_PEAK_EXPORT_FLOOR,
        )
        self.set_peak_export_floor(ec.get(CONF_ENERGY_PEAK_EXPORT_FLOOR))
        self.set_export_need_margin(ec.get(CONF_ENERGY_EXPORT_NEED_MARGIN))
        from .energy_dtg import DtgReconciler
        self._dtg = DtgReconciler(
            self.hass,
            {k: ec.get(k) for k in CONF_ENERGY_DTG_ALL_ENTITY_KEYS},
            notify=lambda t, m, sev: self._send_nm_alert(
                title=t, message=m, severity=sev,
            ),
        )
        self._dtg_tick_capture = (False, None, "no_decision")
        # Build 2: monthly battery RTE measure-and-warn (never auto-sets).
        from homeassistant.util import dt as _dt_rte
        from .energy_rte_measure import RteMeasurer
        try:
            _soc_eid = self._battery._get_entity("battery_soc")
        except Exception:  # noqa: BLE001
            _soc_eid = None
        self._rte_measurer = RteMeasurer(
            self.hass, self._battery,
            notify=lambda t, m, sev: self._send_nm_alert(
                title=t, message=m, severity=sev,
            ),
            soc_entity_id=_soc_eid,
            created_at=_dt_rte.now(),
        )
        # v5.15.x D1 — Envoy write-verification tripwire. Read-only
        # (invariant W-6). Back-reference on the strategy so
        # get_status() surfaces verifier attrs.
        # v5.20.0 D2 fix-up (D-CRIT-1 + re-pass D-MED-2): install real
        # coordinator backref on the battery strategy so D2's
        # `_fire_d2_nm` can locate `_send_nm_alert`. The class had NO
        # `_coord` / `coordinator` attribute; the initial build getattr'd
        # invented attrs and NM was a production no-op. Installed OUTSIDE
        # the WriteVerifier try-block so an unrelated write-verify import
        # failure cannot silently kill the D2 NM path again. Test wiring:
        # assign `strat._coord = fake_coord` directly.
        self._battery._coord = self
        # EC-RESERVE-WRITE-GOVERNOR-1: change-gate memo for the reserve_write
        # row — (path, value, hold_owner) of the last WRITTEN row. RAM-only
        # on purpose: the first reserve write after boot always gets a row.
        self._last_reserve_row_key: tuple[str, int, str | None] | None = None
        try:
            from .energy_write_verify import WriteVerifier
            self._write_verifier = WriteVerifier(hass, self)
            self._battery._write_verifier = self._write_verifier
        except Exception:
            _LOGGER.debug("WriteVerifier init failed (swallowed)", exc_info=True)
            self._write_verifier = None
        # E2: Pool, EV, Smart Plugs
        # EC-HOUSE-ENTITY-DEFAULTS-1 fix-up: pool pump roles come from the
        # role-keyed CM options (pinned on this house); unset = no pool.
        from .energy_const import (
            CONF_ENERGY_POOL_POWER_ENTITY,
            CONF_ENERGY_POOL_SPEED_ENTITY,
            CONF_ENERGY_L1_CIRCUIT_POWER_ENTITY,
            CONF_ENERGY_L1_DRAW_THRESHOLD_W,
            CONF_ENERGY_L1_CIRCUIT_BASE_W,
            DEFAULT_L1_DRAW_THRESHOLD_W,
            DEFAULT_L1_CIRCUIT_BASE_W,
        )
        self._pool = PoolOptimizer(
            hass,
            pool_speed_entity=(
                pool_speed_entity or ec.get(CONF_ENERGY_POOL_SPEED_ENTITY)
            ),
            pool_power_entity=ec.get(CONF_ENERGY_POOL_POWER_ENTITY),
        )
        self._ev = EVChargerController(hass, evse_config=evse_config)
        self._smart_plugs = SmartPlugController(
            hass,
            plug_entities=smart_plug_entities,
            plug_config=plug_config,
            l1_circuit_entity=ec.get(CONF_ENERGY_L1_CIRCUIT_POWER_ENTITY),
            l1_draw_threshold_w=ec.get(
                CONF_ENERGY_L1_DRAW_THRESHOLD_W, DEFAULT_L1_DRAW_THRESHOLD_W
            ),
            l1_circuit_base_w=ec.get(
                CONF_ENERGY_L1_CIRCUIT_BASE_W, DEFAULT_L1_CIRCUIT_BASE_W
            ),
        )

        # v3.11.0: Configured weather entity (for DB logging).
        # v4.7.x Cycle A: _weather_entity is the fallback when WeatherProviderManager
        # is not yet set up. At runtime, _get_active_weather_entity() resolves via
        # the manager first, falling back here. See A4 migration note.
        from .energy_const import DEFAULT_WEATHER_ENTITY
        # EC-HOUSE-ENTITY-DEFAULTS-1 (Rev 5): default now None on 2nd install.
        # Phalanx pins its weather entity into options at setup.
        self._weather_entity: str | None = ec.get(
            CONF_ENERGY_WEATHER_ENTITY, DEFAULT_WEATHER_ENTITY,
        )

        # v3.11.0: Excess solar EVSE config
        self._excess_solar_enabled: bool = ec.get(CONF_ENERGY_EXCESS_SOLAR_ENABLED, False)
        self._excess_solar_soc: int = ec.get(
            CONF_ENERGY_EXCESS_SOLAR_SOC, DEFAULT_EXCESS_SOLAR_SOC_THRESHOLD
        )
        self._excess_solar_kwh: float = ec.get(
            CONF_ENERGY_EXCESS_SOLAR_KWH, DEFAULT_EXCESS_SOLAR_KWH_THRESHOLD
        )
        self._evse_battery_hold_active: bool = False
        self._evse_hold_soc: int | None = None  # Captured SOC at start of EVSE hold
        # EC-EVSE-HOLD-RESERVE-RESEND-1: RAM-only one-shot — the first
        # overlay tick after HA start always sends the hold reserve (heals a
        # restored-ledger vs hardware mismatch the send/skip gate can't see).
        self._evse_overlay_booted_send_done: bool = False
        # v5.17.1 fix-up (B-MED-1): edge-detect completion for eager persist
        self._last_arbitrage_chunk_completed: bool = False

        # =================================================================
        # EVSE Drain-Precedence (Session B1) — knob storage + carrier.
        # ---------------------------------------------------------------
        # Entity setters (`set_dp_*` below) push values into these attrs
        # BEFORE `async_update_entry` writeback (matches OffPeakDrainNumber /
        # PeakBufferTargetNumber pattern at number.py:710+). On first boot
        # `ec.get(...)` reads the merged `{**entry.data, **entry.options}`
        # dict — falls back to the module-const defaults from
        # `energy_const.py` (`CONF_DP_*`). Runtime readers wired by
        # Session B2 read these attrs, not the module constants.
        #
        # `_dp_carrier` is the DrainPrecedenceState instance shared with
        # the state machine module + observability sensor + KV persist /
        # restore paths (_save_evse_state / _restore_evse_state below).
        # =================================================================
        from .energy_const import (
            CONF_ENERGY_DP_ENABLE,
            CONF_ENERGY_DP_EVAL_DELAY_MIN,
            CONF_ENERGY_DP_MARGIN_MIN,
            CONF_ENERGY_DP_MUST_START_BY_MIN,
            CONF_ENERGY_DP_NEEDED_KWH_GARAGE_A,
            CONF_ENERGY_DP_NEEDED_KWH_GARAGE_B,
            CONF_ENERGY_DP_HOUSE_LOAD_SOURCE,
            CONF_DP_ENABLE as _DP_ENABLE_DEFAULT,
            CONF_DP_EVAL_DELAY_MIN as _DP_EVAL_DELAY_DEFAULT,
            CONF_DP_MARGIN_MIN as _DP_MARGIN_DEFAULT,
            CONF_DP_MUST_START_BY_MIN_PAST_MIDNIGHT as _DP_MUST_START_BY_DEFAULT,
            CONF_DP_NEEDED_KWH_GARAGE_A as _DP_NEEDED_A_DEFAULT,
            CONF_DP_NEEDED_KWH_GARAGE_B_FALLBACK as _DP_NEEDED_B_DEFAULT,
            CONF_DP_HOUSE_LOAD_SOURCE as _DP_LOAD_SRC_DEFAULT,
            DP_HOUSE_LOAD_SOURCES as _DP_LOAD_SRC_VALID,
        )
        self._dp_enabled: bool = bool(ec.get(
            CONF_ENERGY_DP_ENABLE, _DP_ENABLE_DEFAULT
        ))
        self._dp_eval_delay_min: int = int(ec.get(
            CONF_ENERGY_DP_EVAL_DELAY_MIN, _DP_EVAL_DELAY_DEFAULT
        ))
        self._dp_margin_min: int = int(ec.get(
            CONF_ENERGY_DP_MARGIN_MIN, _DP_MARGIN_DEFAULT
        ))
        self._dp_must_start_by_min: int = int(ec.get(
            CONF_ENERGY_DP_MUST_START_BY_MIN, _DP_MUST_START_BY_DEFAULT
        ))
        self._dp_needed_kwh_garage_a: float = float(ec.get(
            CONF_ENERGY_DP_NEEDED_KWH_GARAGE_A, _DP_NEEDED_A_DEFAULT
        ))
        self._dp_needed_kwh_garage_b: float = float(ec.get(
            CONF_ENERGY_DP_NEEDED_KWH_GARAGE_B, _DP_NEEDED_B_DEFAULT
        ))
        _load_src = ec.get(
            CONF_ENERGY_DP_HOUSE_LOAD_SOURCE, _DP_LOAD_SRC_DEFAULT
        )
        if _load_src not in _DP_LOAD_SRC_VALID:
            _load_src = _DP_LOAD_SRC_DEFAULT
        self._dp_house_load_source: str = str(_load_src)

        # v5.21.0 fix-up (SECOND OPERATOR ADDITION 2026-07-17) — three D2
        # detection knobs promoted from rung-1 module constants to rung-2
        # options. Seed from entry.options with the module constants as
        # defaults; live-apply via `_EC_SETTER_DISPATCH` (`set_soc_divergence_*`
        # / `set_cloud_lag_alert_s`). Read sites in `energy_battery.py`
        # (`_evaluate_soc_divergence`, `_evaluate_cloud_settings_lag`)
        # prefer these attrs on `self._battery`, falling back to the
        # constants when the attr is missing.
        from .energy_const import (
            CONF_SOC_DIVERGENCE_THRESHOLD_PP as _SOC_DIV_TH_DEFAULT,
            CONF_SOC_DIVERGENCE_DWELL_MIN as _SOC_DIV_DWELL_DEFAULT,
            CONF_CLOUD_LAG_ALERT_S as _CLOUD_LAG_ALERT_DEFAULT,
            CONF_ENERGY_SOC_DIVERGENCE_THRESHOLD_PP as _K_SOC_DIV_TH,
            CONF_ENERGY_SOC_DIVERGENCE_DWELL_MIN as _K_SOC_DIV_DWELL,
            CONF_ENERGY_CLOUD_LAG_ALERT_S as _K_CLOUD_LAG_ALERT,
        )
        try:
            self._battery._soc_divergence_threshold_pp = int(ec.get(
                _K_SOC_DIV_TH, _SOC_DIV_TH_DEFAULT,
            ))
            self._battery._soc_divergence_dwell_min = int(ec.get(
                _K_SOC_DIV_DWELL, _SOC_DIV_DWELL_DEFAULT,
            ))
            self._battery._cloud_lag_alert_s = int(ec.get(
                _K_CLOUD_LAG_ALERT, _CLOUD_LAG_ALERT_DEFAULT,
            ))
        except Exception:  # noqa: BLE001 — defensive; battery is post-constructed
            _LOGGER.debug("D2-knob seed onto _battery failed", exc_info=True)

        # Carrier — Session B2 mutates via try_transition(); observability
        # sensor + KV persist/restore mount this instance directly.
        from .energy_drain_precedence import DrainPrecedenceState
        self._dp_carrier: DrainPrecedenceState = DrainPrecedenceState()
        # Session B2b-i: DP-owned decision-SOC field, distinct from
        # `_evse_hold_soc` (which the EVSE-hold overlay uses). When
        # `_apply_dp_transition` claims a DP pause and requires the reserve
        # floor to include `drain_target`, this field carries the drain
        # target %; the update-in-place leg of `_apply_evse_battery_hold`
        # reads it and folds it into the max()-composition (INV-DP3 fit
        # supremacy). None outside an active DP TRANSITIONED window.
        self._dp_decision_soc: int | None = None

        # v4.0.18: EV grid import cap
        self._grid_import_cap_enabled: bool = ec.get(
            CONF_ENERGY_GRID_IMPORT_CAP_ENABLED, False)
        self._grid_import_cap_kw: float = float(ec.get(
            CONF_ENERGY_GRID_IMPORT_CAP_KW, DEFAULT_GRID_IMPORT_CAP_KW))

        # v4.2.10: EV TOU management toggle (was always-on)
        self._ev_tou_enabled: bool = True

        # Pass-2 P2-HIGH-1 — last-known-good latch for the live
        # charge_from_grid switch read. Survives Envoy blips so the
        # breaker resume guards stay engaged across an `unavailable`/
        # `unknown` window. RAM-only is acceptable: on first boot the
        # default False is correct (no prior grid charge); subsequent
        # ticks update it from clean on/off reads.
        self._last_known_grid_charge_on: bool = False
        # EC-DEGRADED-DATA-POLICY-1 D2b (plan review #1 C1-2): UTC stamp of
        # the last explicit `off` read of the write-leg CFG switch in the
        # breaker chokepoint. The command ledger counts as "ON" only when
        # its stamp is NEWER than this (a manual stop never advances the
        # ledger). RAM-only: after a restart the persisted ledger is the
        # sole fail-closed memory (more holding, fail-safe).
        self._last_cfg_off_read_at = None
        # Review A M1 — UTC stamp of the latest CFG `turn_on` DISPATCH on
        # any path (decision tick, manager evaluate path), refreshed on
        # EVERY turn_on even when the ledger value did not change. The
        # ledger's own `_at` only moves on a value change, so a re-sent
        # turn_on after an `off` read would otherwise read as "off".
        self._last_cfg_on_dispatch_at = None
        # R2-8 — first tick on which the unknown-leg path forced breaker
        # intent; None when not forced.
        self._cfg_unknown_forced_since = None

        # v4.2.17: EV battery drain protection
        from .energy_const import (
            DEFAULT_EV_BATTERY_DRAIN_SOC_THRESHOLD,
            CONF_ENERGY_EV_BATTERY_DRAIN_SOC,
        )
        self._ev_battery_drain_soc: int = int(ec.get(
            CONF_ENERGY_EV_BATTERY_DRAIN_SOC,
            DEFAULT_EV_BATTERY_DRAIN_SOC_THRESHOLD))

        # evse-charge-onset cycle — seed the onset knob from entry.options
        # (single source of truth per plan; no RestoreEntity). The setter
        # fan-out (`set_ev_charge_onset_time`) is invoked once controllers
        # are constructed further down; store the raw value here.
        from .energy_const import (
            CONF_ENERGY_EVSE_CHARGE_ONSET_TIME,
            DEFAULT_ENERGY_EVSE_CHARGE_ONSET_TIME,
        )
        self._ev_charge_onset_time_seed: str | None = ec.get(
            CONF_ENERGY_EVSE_CHARGE_ONSET_TIME,
            DEFAULT_ENERGY_EVSE_CHARGE_ONSET_TIME,
        )
        # evse-charge-onset §10 — attribute-only daytime discriminator
        # snapshot, published to `binary_sensor.ura_ev_charge_onset_gate_open`
        # via `extra_state_attributes`. Read side must tolerate None
        # (pre-first-tick), which is why we initialize it here.
        self._last_soc_recovered: bool | None = None
        # Fan out to controllers immediately (they were constructed above).
        try:
            self.set_ev_charge_onset_time(self._ev_charge_onset_time_seed)
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "EV charge-onset seed apply failed (swallowed)", exc_info=True,
            )
        # Rev 6 D-A — seed the enable toggle from entry.options too.
        from .energy_const import (
            CONF_ENERGY_EVSE_CHARGE_ONSET_ENABLED,
            DEFAULT_ENERGY_EVSE_CHARGE_ONSET_ENABLED,
        )
        self._ev_charge_onset_enabled_seed: bool = bool(ec.get(
            CONF_ENERGY_EVSE_CHARGE_ONSET_ENABLED,
            DEFAULT_ENERGY_EVSE_CHARGE_ONSET_ENABLED,
        ))
        # Rev 6 D-A — coord-level mirror (see setter docstring; the
        # switch factory's `is_on` reads this attribute directly).
        self._ev_charge_onset_enabled: bool = self._ev_charge_onset_enabled_seed
        try:
            self.set_ev_charge_onset_enabled(self._ev_charge_onset_enabled_seed)
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "EV charge-onset enable seed apply failed", exc_info=True,
            )

        # v4.7.6 D2/D3.2: EV fill-priority pause SOC threshold (runtime-tunable
        # via number.ura_energy_coordinator_fill_priority_soc). Seeded from
        # entry.options on first install; RestoreEntity is canonical thereafter.
        from .energy_const import (
            CONF_ENERGY_FILL_PRIORITY_SOC,
            DEFAULT_FILL_PRIORITY_SOC,
        )
        self._fill_priority_soc: int = int(ec.get(
            CONF_ENERGY_FILL_PRIORITY_SOC,
            DEFAULT_FILL_PRIORITY_SOC,
        ))

        # v4.7.6 D4: edge-detection state for "first fill-priority pause per day"
        # NM trip. Tracks previous-tick non-empty state.
        self._fill_priority_was_empty: bool = True
        # ISO date string (YYYY-MM-DD) of the day we last fired the NM trip;
        # resets implicitly at midnight when the date string changes.
        self._fill_priority_nm_trip_date: str | None = None

        # E3: Circuit monitoring + generator
        # v4.2.0: Configurable circuit sources
        from .energy_const import (
            CONF_ENERGY_CIRCUIT_EXTRA_ENTITIES,
            CONF_ENERGY_CIRCUIT_EXCLUDE_ENTITIES,
            CONF_ENERGY_CIRCUIT_AUTODISCOVER_SPAN,
            CONF_ENERGY_GENERATOR_ENTITY,
        )
        self._circuits = SPANCircuitMonitor(
            hass,
            extra_entities=ec.get(CONF_ENERGY_CIRCUIT_EXTRA_ENTITIES, []),
            exclude_entities=ec.get(CONF_ENERGY_CIRCUIT_EXCLUDE_ENTITIES, []),
            autodiscover_span=ec.get(CONF_ENERGY_CIRCUIT_AUTODISCOVER_SPAN, True),
        )
        generator_entity = ec.get(CONF_ENERGY_GENERATOR_ENTITY)
        self._generator = GeneratorMonitor(
            hass, status_entity=generator_entity
        ) if generator_entity else GeneratorMonitor(hass)

        # E4: Billing + cost tracking
        # v4.2.0: Optional direct grid import/export sensors (Emporia mains)
        from .energy_const import (
            CONF_ENERGY_GRID_IMPORT_ENTITY,
            CONF_ENERGY_GRID_EXPORT_ENTITY,
            CONF_ENERGY_UTILITY_METER_ENTITY,
        )
        self._grid_import_entity: str | None = ec.get(CONF_ENERGY_GRID_IMPORT_ENTITY)
        self._utility_meter_entity: str | None = ec.get(CONF_ENERGY_UTILITY_METER_ENTITY)
        # EC-BILL-UTILITY-DIVERGENCE-FROM-STATS-1: utility hourly statistic
        # ids (blank import id = feature off / kill switch). Refresh runs as a
        # tracked background task scheduled from the decision cycle and is
        # NEVER awaited by it (plan Rev 2 H1).
        from .energy_const import (
            CONF_ENERGY_UTILITY_EXPORT_STATISTIC_ID,
            CONF_ENERGY_UTILITY_IMPORT_STATISTIC_ID,
        )
        self._utility_import_stat_id: str = str(
            ec.get(CONF_ENERGY_UTILITY_IMPORT_STATISTIC_ID) or ""
        ).strip()
        self._utility_export_stat_id: str = str(
            ec.get(CONF_ENERGY_UTILITY_EXPORT_STATISTIC_ID) or ""
        ).strip()
        self._utility_stats_last_run: datetime | None = None
        self._utility_stats_inflight: bool = False
        self._utility_stats_task = None
        self._bill_cycle_reseed_task = None
        self._utility_stats_cache: dict[str, Any] | None = None
        # EC-BILL-PREDICTION-FORECAST-1: ledger ops wait for the restore so a
        # refresh racing setup cannot be clobbered by the restored payload.
        self._bill_ledger_ready: bool = False
        self._utility_stats_error: str | None = None
        self._utility_stats_refreshed_at: str | None = None
        self._utility_stats_ids_used: tuple[str, str] | None = None
        self._utility_stats_closed: bool = False

        # SolarFollowController D1 — construct AFTER the grid entity block so
        # ec.get(...) has run (§5 institutional-context note: constructing at
        # __init__ line 293 would silently pass None for both grid entities).
        from .energy_const import (
            CONF_ENERGY_SOLAR_FOLLOW_GRID_ENTITY,
            CONF_ENERGY_SOLAR_FOLLOW_GRID_FALLBACK_ENTITY,
            DEFAULT_SOLAR_FOLLOW_GRID_ENTITY,
            DEFAULT_SOLAR_FOLLOW_GRID_FALLBACK_ENTITY,
        )
        from .energy_pool import SolarFollowController
        self._solar_follow = SolarFollowController(
            hass,
            self,
            self._ev,
            None,  # db attached in _setup_coordinator; timer registered there too
            ec.get(
                CONF_ENERGY_SOLAR_FOLLOW_GRID_ENTITY,
                DEFAULT_SOLAR_FOLLOW_GRID_ENTITY,
            ),
            ec.get(
                CONF_ENERGY_SOLAR_FOLLOW_GRID_FALLBACK_ENTITY,
                DEFAULT_SOLAR_FOLLOW_GRID_FALLBACK_ENTITY,
            ),
        )
        self._solar_follow_timer_unsub = None
        # CF-10 fix-up: read the persisted confirm value from options at
        # coordinator __init__ so the operator-tunable rung-3 knob is
        # authoritative regardless of Number entity timing. The Number's
        # one-shot _push still overrides at runtime; this seeds startup so
        # the first tick observes the persisted value even if the entity
        # has not yet added_to_hass.
        try:
            from .energy_const import (
                CONF_ENERGY_EXCESS_SOLAR_CONFIRM,
                SOLAR_FOLLOW_UP_MIN_TICKS,
            )
            _confirm = ec.get(CONF_ENERGY_EXCESS_SOLAR_CONFIRM)
            if _confirm is not None:
                self._solar_follow._up_min_ticks = max(1, min(10, int(_confirm)))
            else:
                self._solar_follow._up_min_ticks = SOLAR_FOLLOW_UP_MIN_TICKS
        except (TypeError, ValueError, ImportError):
            pass
        # WIGTON-EVSE-EVIQO-1 (PLANNING_ec_charger_only_profile.md) — the two
        # config-derived predicates, computed ONCE here (a reload is the only
        # way either changes; no live-health input, so no flap) and pushed to
        # every owner that reads them.
        self._apply_charger_only_profile(ec)
        from .energy_const import (
            CONF_ENERGY_BILLING_SOURCE,
            DEFAULT_ENERGY_BILLING_SOURCE,
        )
        # EC-BILL-CYCLE-DAY-WIRED-1: the configured cycle day was never
        # passed in, so both trackers ran on the default 23.
        from .energy_const import (
            CONF_ENERGY_BILL_CYCLE_DAY,
            DEFAULT_BILL_CYCLE_START_DAY,
            clamp_bill_cycle_day,
        )
        _bill_cycle_day = clamp_bill_cycle_day(
            ec.get(CONF_ENERGY_BILL_CYCLE_DAY, DEFAULT_BILL_CYCLE_START_DAY)
        )
        self._billing = CostTracker(
            hass, self._tou,
            bill_cycle_day=_bill_cycle_day,
            net_power_entity=ec.get(CONF_ENERGY_NET_POWER_ENTITY),
            solar_entity=ec.get(CONF_ENERGY_SOLAR_ENTITY),
            grid_import_entity=ec.get(CONF_ENERGY_GRID_IMPORT_ENTITY),
            grid_export_entity=ec.get(CONF_ENERGY_GRID_EXPORT_ENTITY),
            billing_source=ec.get(
                CONF_ENERGY_BILLING_SOURCE, DEFAULT_ENERGY_BILLING_SOURCE
            ),
        )
        # Energy Savings Unification (cycle #7): peak-avoidance accumulator.
        # Isolated from CostTracker so any fault here cannot touch
        # cost_today / cost_this_cycle / predicted_bill.
        from .energy_billing import PeakAvoidanceTracker
        self._peak_avoidance = PeakAvoidanceTracker(
            hass, bill_cycle_day=_bill_cycle_day,
        )
        # Lifetime baseline cache (loaded lazily on first accumulate).
        self._savings_baselines: dict[str, dict] = {}
        self._savings_baselines_loaded: bool = False
        # EC-COST-AND-FORECAST-MATH-1 D1: B2 arbitrage inventory (restored
        # lazily from energy_state before the first applied tick).
        from .energy_billing import ArbitrageInventory
        self._arb_inventory: ArbitrageInventory = ArbitrageInventory()
        self._arb_inventory_loaded: bool = False
        self._arb_inventory_changed_ticks: int = 0

        # E5: Forecasting + prediction
        # v4.1.1 B4 L2: Room power profiles + occupancy weighting
        self._power_profiles = RoomPowerProfile()
        # Runtime toggle — init from config, overridable by switch entity
        self._occupancy_weighted = ec.get("occupancy_weighted_energy", False)
        self._room_ids = self._collect_room_ids()

        weather_ent = (entity_config or {}).get(CONF_ENERGY_WEATHER_ENTITY)
        self._predictor = DailyEnergyPredictor(
            hass,
            battery_soc_entity=ec.get(CONF_ENERGY_BATTERY_SOC_ENTITY),
            # EC-PREDICTOR-SOLCAST-UNWIRED-1: DEFAULT_SOLCAST_* are None
            # since 36b08ba78, so the predictor MUST get the configured ids
            # (same entity_config keys BatteryStrategy's entity map reads).
            solcast_today_entity=ec.get(CONF_ENERGY_SOLCAST_TODAY_ENTITY),
            solcast_remaining_entity=ec.get(CONF_ENERGY_SOLCAST_REMAINING_ENTITY),
            weather_entity=weather_ent,
            battery_capacity_entity=ec.get(CONF_ENERGY_BATTERY_CAPACITY_ENTITY),
            # v4.1.1: Lazy lookup — survives integration reloads
            bayesian_predictor=lambda: hass.data.get(_DOMAIN, {}).get("bayesian_predictor"),
            power_profiles=self._power_profiles,
            room_ids=self._room_ids,
            occupancy_enabled_fn=lambda: self._occupancy_weighted,
            # H2 (2026-07-13): live battery power (W, +charging/-discharging)
            # sourced from the BatteryStrategy accessor. Callable lets the
            # predictor consult the CURRENT rate at estimate-time rather
            # than a stale snapshot.
            battery_power_w_fn=lambda: (
                self._battery.battery_power_w
                if self._battery is not None else None
            ),
        )
        self._accuracy = AccuracyTracker()

        # Hold cache for battery_full_time (survives brief Envoy outages)
        self._last_battery_full_time: str | None = None

        # v4.3.0 D4: Arbitrage cycle accounting state. Tracks SOC at the start
        # of the current arbitrage segment so each decision tick can compute
        # the kWh delta and persist a cycle row. None when arbitrage is inactive.
        self._arbitrage_prev_soc: float | None = None
        # Cached rollup refreshed each tick after cycle accounting; sensors
        # read from this synchronously. Empty until first refresh.
        self._arbitrage_status_cache: dict[str, Any] = {}

        # E6: HVAC constraints + covers
        self._hvac_constraint_mode: str = "normal"
        self._hvac_constraint_offset: float = 0.0
        self._hvac_constraint_reason: str = ""
        # HVAC-PRECOOL-NO-CONSTRAINT-POST-BOOT-1: stash max_runtime so the
        # producer-owned pull helper can rebuild the SAME EnergyConstraint
        # payload the dispatch site emits (fed through _build_energy_constraint).
        self._hvac_constraint_max_runtime: int | None = None
        self._last_published_constraint: str = ""  # track to avoid duplicate signals
        self._energy_situation: str = "normal"
        # E6 v3.9.0: Load shedding + configurable constraints
        # (ec already assigned above)
        self._load_shedding_enabled: bool = ec.get(
            CONF_ENERGY_LOAD_SHEDDING_ENABLED, False
        )
        self._load_shedding_threshold_kw: float = ec.get(
            CONF_ENERGY_LOAD_SHEDDING_THRESHOLD, DEFAULT_LOAD_SHEDDING_THRESHOLD_KW
        )
        self._load_shedding_sustained_minutes: int = ec.get(
            CONF_ENERGY_LOAD_SHEDDING_SUSTAINED_MINUTES, DEFAULT_LOAD_SHEDDING_SUSTAINED_MINUTES
        )
        self._load_shedding_mode: str = ec.get(
            CONF_ENERGY_LOAD_SHEDDING_MODE, LOAD_SHEDDING_MODE_FIXED
        )
        self._constraint_coast_offset: float = ec.get(
            CONF_ENERGY_CONSTRAINT_COAST_OFFSET, DEFAULT_CONSTRAINT_COAST_OFFSET
        )
        # RETIRED 2026-09-18 (HVAC-D5... cycle): the EC-constraint
        # pre_cool branch that consumed this was deleted (phase-blind
        # + inert; superseded by Path A surplus-banking in v5.7.1).
        # The CONF key + read are KEPT (tombstone) so a stored config
        # entry does not strand on load. The PRINCIPLE the branch was
        # reaching for — anticipatory off-peak GRID pre-cool for
        # hot-forecast + low-morning-SOC days, which Path A
        # (surplus-only) does NOT cover — is preserved on card
        # EC-GRID-ANTICIPATORY-PRECOOL-GAP-1.
        self._constraint_precool_offset: float = ec.get(
            CONF_ENERGY_CONSTRAINT_PRECOOL_OFFSET, DEFAULT_CONSTRAINT_PRECOOL_OFFSET
        )
        self._constraint_preheat_offset: float = ec.get(
            CONF_ENERGY_CONSTRAINT_PREHEAT_OFFSET, DEFAULT_CONSTRAINT_PREHEAT_OFFSET
        )
        self._constraint_shed_offset: float = ec.get(
            CONF_ENERGY_CONSTRAINT_SHED_OFFSET, DEFAULT_CONSTRAINT_SHED_OFFSET
        )
        self._preheat_temp_threshold: float = ec.get(
            CONF_ENERGY_PREHEAT_TEMP_THRESHOLD, DEFAULT_PREHEAT_TEMP_THRESHOLD
        )
        # Load shedding state tracking
        self._sustained_import_readings: list[float] = []
        self._load_shedding_active_level: int = 0  # 0=none, 1-4=cascade level
        self._learned_threshold_kw: float | None = None  # auto-learned from history
        self._peak_import_history: list[float] = []  # for learning
        self._load_shedding_grace_cycles: int = 0  # suppress de-escalation after restore
        # load-shedding-correctness D4: most-recent shed release reason, for
        # the load_shedding_status sensor surface. One of:
        #   None | "auto" | "respect_manual_off" | "deferred_to_other_owner"
        #   | "respect_manual_speed_change" | "restart_restored"
        self._last_release_reason: str | None = None
        # A/B-HIGH-3 fix-up: cached bundle JSON string for write-on-change
        # throttling in `_periodic_db_writes`. None until first save.
        self._last_load_shed_bundle_str: str | None = None

        self._decision_timer_unsub = None
        # EC-SHUTDOWN-SAVE-AFTER-WRITER-CLOSED-1: Stage-1 shutdown-job handle
        # + "stop persist already ran" latch (teardown skips the re-save).
        self._stop_save_unsub = None
        self._stop_persist_done = False
        # Set by the stop job: no decision cycle / TOU re-arm / DP fire after.
        self._ec_stopping = False
        # v5.17.3 D1: point-in-time listener for at-boundary TOU tick.
        # A periodic tick at 5min interval lags a TOU transition by up to
        # 5 minutes. This handle fires ONE extra `_async_decision_cycle`
        # at (next_boundary + TOU_BOUNDARY_TICK_DELAY_S) — real wall clock,
        # no synthetic-clock override — so the cycle evaluates the just-
        # started period exactly like a periodic tick would. Then re-arms.
        # Cancelled in `async_teardown`; stored separately from the periodic
        # timer so we don't accidentally double-unsub.
        self._tou_boundary_unsub = None
        # EC-OUTAGE-LEDGER (Stage L): evidence-only nws_alert / grid_outage
        # ledger. Per-tick hook in `_decision_cycle_body` via
        # `_outage_ledger_tick`; cloud sweep armed in `async_setup`,
        # cancelled in `async_teardown`.
        from .energy_outage_ledger import OutageLedger
        self._outage_ledger = OutageLedger(hass)
        # Session B2b-ii: drain-precedence must-start-by fire timer.
        # Set by `_arm_dp_must_start_by_timer` when the state machine
        # enters TRANSITIONED with a live `_dp_carrier.must_start_by_dt`;
        # fires `_on_dp_must_start_by` at the deadline which routes to
        # `_apply_dp_must_start_release` (releases the DP pause + turns
        # EVSEs back on if TOU/grid state allow). Cancellable via
        # `_cancel_dp_must_start_by_timer` on clean reversion or state
        # exit; KV-resurrectable through `restore_from_blob`'s expiry
        # guard (a re-armed timer past the KV `must_start_by_dt` will be
        # rejected by the guard and re-fire on the next decision tick).
        self._dp_must_start_unsub = None
        # Re-entrancy guard: the boundary tick may fire while a periodic
        # tick is already running. Concurrent runs would race the shared
        # `_last_battery_decision` / `_last_reserve_level_desired` stamps.
        # Coordinator has no pre-existing cycle lock; add a cheap async-safe
        # in-flight flag (single-threaded event loop → bool assignment is
        # atomic). See `_async_decision_cycle` docstring.
        self._cycle_in_flight: bool = False

        # Observation mode: sensors compute, no actions executed
        self._observation_mode: bool = False

        # OC Phase 5 Pillar A handshake — unsub for SIGNAL_OPTIMIZER_INTENT.
        # Stored separately so async_setup can detect re-entry (options reload)
        # and skip a double-subscribe; also appended to ``_unsub_listeners``
        # so BaseCoordinator.async_teardown clears it (Bug Class #50 / #19).
        self._optimizer_intent_unsub = None
        # Reason string for the most recent ``honor_optimizer_intent`` veto.
        # Read by ``_on_optimizer_intent`` immediately after evaluation so a
        # concurrent intent can't race us — the value is reset at the top of
        # every honor call, so reads are valid only inside the same callback.
        self._last_veto_reason: str | None = None

        # v4.7.x D2 fix-up H1 + boot-decoupling C7 fix: track sub-switch
        # deferred-restore convergence DYNAMICALLY.  The counter starts at
        # 0 and is incremented by each registering switch via
        # register_sub_switch_for_restore_accounting() at construction time
        # (called from the factory body and HVACDynamicPresetSwitch.__init__).
        # This replaces the prior hardcoded 6, which was stale (real
        # population is 8: 7 factory EC sub-switches + HVACDynamicPresetSwitch)
        # and would early-converge ECSubSwitchesSyncedSensor and mask a
        # genuinely stuck switch.
        self._pending_sub_switch_restores: int = 0
        # Track which switches have registered so reload-resets don't
        # double-count.  Key = unique_suffix string supplied by the caller.
        self._registered_sub_switches: set[str] = set()

        # State tracking
        self._last_battery_decision: dict[str, Any] = {}
        self._tou_transition_count: int = 0
        self._last_reset_date: str = ""
        self._cycle_count: int = 0  # v3.11.0: for throttling DB writes

        # Envoy lifetime consumption snapshot for accurate daily tracking.
        # At each date change, delta = current - snapshot = true daily consumption.
        # Uses Envoy's consumption CT (includes grid + solar self-consumed + battery).
        self._lifetime_consumption_snapshot: float | None = None

        # v3.14.0: Additional lifetime snapshots for derived consumption.
        # NOTE (COVERAGE-EVENING-ATTRIBUTION-DRIFT-1, measured 2026-09-23): on this
        # Envoy lifetime_energy_consumption is TOTAL home consumption (total - net
        # = production - export to 5 decimals); lifetime_net_energy_consumption is
        # the net figure. The derived formula below does not depend on either.
        # True consumption = grid_import + solar_self_consumed + net_battery_discharge.
        self._lifetime_production_snapshot: float | None = None
        # EC-SOLAR-LIFETIME-COUNTER-FLAP-1: in-memory high-water mark of the
        # production counter (flap rejection; see _production_not_flapped).
        self._lifetime_production_hwm: float | None = None
        # Set when restore invalidated the production snapshot (provenance
        # mismatch); cleared at the midnight reset. Day-scoped.
        self._production_snapshot_poisoned: bool = False
        self._lifetime_net_import_snapshot: float | None = None
        self._lifetime_net_export_snapshot: float | None = None
        self._lifetime_battery_charged_snapshot: float | None = None
        self._lifetime_battery_discharged_snapshot: float | None = None

        # Cached forecast temps (updated each decision cycle via async service)
        self._cached_forecast_high: float | None = None
        self._cached_forecast_low: float | None = None
        # v4.7.x Cycle A: apparent-temp forecast high from WeatherProviderManager
        self._cached_apparent_forecast_high: float | None = None

        # v4.7.1 Cycle B: Dynamic Preset Override Source
        # Master enable — seeded from CM options; runtime-tunable via switch
        from .energy_const import CONF_DYNAMIC_PRESET_ENABLED, DEFAULT_DYNAMIC_PRESET_ENABLED
        self._dynamic_preset_enabled: bool = ec.get(
            CONF_DYNAMIC_PRESET_ENABLED, DEFAULT_DYNAMIC_PRESET_ENABLED
        )
        # v5.7.1 — Energy Saver Pre-Cool (EC-owned operator surfaces).
        # Replaces the v4.7-era CONF_HVAC_SOLAR_BANK_ENABLED toggle, which
        # was retired in v5.7.1 (PLANNING_v5.7.x_energy_pre_cool_unification.md
        # D3). The CONF_HVAC_SOLAR_BANK_ENABLED value (if present in
        # options) is migrated to CONF_ENERGY_PRECOOL_ENABLED at
        # async_migrate_entry time — by the time we hit this constructor
        # the new key is authoritative. HVACPredictor reads these via
        # _is_energy_precool_enabled() / _get_energy_precool_offset() /
        # _get_energy_precool_scope() to drive the unified Energy Saver
        # Pre-Cool branch in _check_pre_conditioning.
        from .hvac_const import (
            CONF_ENERGY_PRECOOL_ENABLED,
            DEFAULT_ENERGY_PRECOOL_ENABLED,
            CONF_ENERGY_PRECOOL_OFFSET,
            DEFAULT_ENERGY_PRECOOL_OFFSET,
            CONF_ENERGY_PRECOOL_SCOPE,
            DEFAULT_ENERGY_PRECOOL_SCOPE,
            ENERGY_PRECOOL_SCOPE_VALUES,
        )
        self._energy_precool_enabled: bool = bool(ec.get(
            CONF_ENERGY_PRECOOL_ENABLED, DEFAULT_ENERGY_PRECOOL_ENABLED,
        ))
        self._energy_precool_offset: float = float(ec.get(
            CONF_ENERGY_PRECOOL_OFFSET, DEFAULT_ENERGY_PRECOOL_OFFSET,
        ))
        _raw_scope = ec.get(
            CONF_ENERGY_PRECOOL_SCOPE, DEFAULT_ENERGY_PRECOOL_SCOPE,
        )
        self._energy_precool_scope: str = (
            _raw_scope if _raw_scope in ENERGY_PRECOOL_SCOPE_VALUES
            else DEFAULT_ENERGY_PRECOOL_SCOPE
        )
        # Lazily instantiated on first evaluate call (avoids circular import at __init__).
        self._dynamic_preset_source: Any = None
        # Accumulated overrides per zone from the most recent evaluate call.
        # Key: zone_id, Value: list[PresetOverride]
        self._dynamic_preset_overrides: dict[str, list] = {}
        # v4.7.7 B2: skip_reason per zone from the most recent evaluate call.
        # Populated when overrides is empty for that zone; missing key means
        # the zone produced overrides (no skip).
        # Allowed reasons: see canonical `DPM_SKIP_REASONS` frozenset in
        # energy_const.py (single source of truth — fix-up B-H2 v4.7.17.2).
        # Read by DynamicPresetOverridesAppliedSensor.extra_state_attributes
        # to expose the per-zone reason on the existing skipped_zones attr.
        self._dynamic_preset_skip_reasons: dict[str, str] = {}
        # v4.7.9 D2: previous-tick snapshot of skip_reasons for the new
        # SIGNAL_DPM_SKIP_REASONS_UPDATED edge detection. Init to {} so the
        # first tick against an empty reasons dict does NOT spuriously fire.
        # First tick with non-empty reasons WILL fire (correct — real state
        # change from "no signal yet" to "first reason").
        self._dynamic_preset_skip_reasons_prev: dict[str, str] = {}

        # Envoy availability tracking
        self._envoy_unavailable_count: int = 0
        self._envoy_last_available: str | None = None
        # EC Envoy boot-decoupling D7: degraded observability.
        # `_envoy_degraded` is True while the per-cycle envoy read is
        # unavailable (critical envoy entities missing/unavailable this
        # cycle); `_envoy_degraded_since` is the ISO timestamp at which
        # the current degraded streak began (None when not degraded).
        # Surfaced as attributes on sensor.ura_energy_envoy_status.
        self._envoy_degraded: bool = False
        self._envoy_degraded_since: str | None = None
        # v4.3.0 D6: timestamp of most recent cross-check data anomaly. When
        # set within the last hour, EnvoyStatusSensor reports "stale" even
        # though state objects look fresh — covers the v4.2.28 latent defect
        # where envoy_status said "online" while data was zeroed/wrong after
        # an Envoy reboot.
        self._envoy_data_anomaly_at: str | None = None
        # Cross-check: last logged divergence (avoid log spam)
        self._last_crosscheck_hour: int = -1
        # Throttle peak import DB saves to once per hour
        # v4.2.6: Initialize to current hour to defer first-cycle write (was -1)
        from homeassistant.util import dt as _dt_util
        _current_hour = _dt_util.now().hour
        self._last_peak_save_hour: int = _current_hour
        self._last_profile_save_hour: int = _current_hour
        self._peak_import_dirty: bool = False

        # v3.13.2+: MetricBaselines for learned anomaly detection
        from .coordinator_diagnostics import MetricBaseline
        # Load shedding: cap at 1500 samples (~30 days of peak data) for recency
        self._peak_import_baseline: MetricBaseline = MetricBaseline(
            metric_name="peak_import_kw",
            coordinator_id="energy",
            scope="load_shedding",
            max_samples=1500,
        )
        # v3.13.3: Additional EC baselines
        self._soc_at_peak_baseline: MetricBaseline = MetricBaseline(
            metric_name="soc_at_peak_start",
            coordinator_id="energy",
            scope="battery",
            max_samples=365,  # ~1 year of daily readings
        )
        self._daily_import_cost_baseline: MetricBaseline = MetricBaseline(
            metric_name="daily_import_cost",
            coordinator_id="energy",
            scope="billing",
            max_samples=365,
        )
        self._solar_forecast_error_baseline: MetricBaseline = MetricBaseline(
            metric_name="solar_forecast_error_pct",
            coordinator_id="energy",
            scope="forecast",
            max_samples=365,
        )

        # v4.6.9 D3: Decision stream ring buffer — capped at 20 entries.
        # Bug Class #25 (bounded list): deque(maxlen=20) enforces the hard cap.
        # Each entry: { timestamp_iso, action, reason, tou_period, target_entity }
        self._decision_buffer: collections.deque = collections.deque(maxlen=20)

    # ------------------------------------------------------------------
    # v4.6.9 D3: Decision stream helpers
    # ------------------------------------------------------------------

    def _record_decision(
        self,
        action: str,
        reason: str,
        target_entity: str | None = None,
    ) -> None:
        """Append a decision entry to the ring buffer.

        **Threading contract** (Tier 2-DB Reviewer A H1): MUST be called from
        the HA event loop. Do NOT invoke from a thread executor — deque mutation
        is safe under CPython's GIL but `get_recent_decisions()` snapshots via
        `list(buffer)` and a concurrent appender from a thread could observe
        a partial view. All current callers are event-loop-bound; future
        sensor platforms must follow the same constraint.

        Bug Class #11: timestamp is UTC ISO 8601 string, never a datetime obj.
        Bug Class #22: tou_period is read directly from TOURateEngine._VALID_PERIODS
                       vocabulary (peak | mid_peak | off_peak).
        Bug Class #25: deque(maxlen=20) enforces hard cap — no list growth.
        """
        from homeassistant.util import dt as dt_util
        try:
            tou_period: str = self._tou.get_current_period()
        except Exception:
            tou_period = "off_peak"
        entry: dict[str, Any] = {
            "timestamp_iso": dt_util.utcnow().isoformat(),
            "action": action,
            "reason": reason,
            "tou_period": tou_period,
            "target_entity": target_entity,
        }
        self._decision_buffer.append(entry)
        _LOGGER.debug(
            "Energy decision recorded: action=%s reason=%s tou_period=%s target=%s",
            action, reason, tou_period, target_entity,
        )

    def get_recent_decisions(self) -> dict[str, Any]:
        """Return decision stream data for the sensor.

        Returns a dict with:
          - decisions: list[dict] — last 20 decisions, newest first
          - count_24h: int — number of decisions in the last 24h
          - last_action_at_iso: str | None — timestamp of most recent entry

        Bug Class #29: covers empty-buffer branch (count_24h=0, empty list).
        Bug Class #37: stable shape — all three keys always present.
        """
        # Tier 2-DB Reviewer A H2 fix: imports at function top, not loop body.
        from datetime import datetime, timedelta, timezone

        from homeassistant.util import dt as dt_util

        all_entries = list(self._decision_buffer)  # oldest→newest
        newest_first = list(reversed(all_entries))

        if not newest_first:
            return {
                "decisions": [],
                "count_24h": 0,
                "last_action_at_iso": None,
            }

        cutoff = dt_util.utcnow() - timedelta(hours=24)
        count_24h = 0
        for entry in all_entries:
            try:
                ts = datetime.fromisoformat(entry["timestamp_iso"])
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                if ts >= cutoff:
                    count_24h += 1
            except Exception:
                pass

        last_action_at_iso: str | None = newest_first[0].get("timestamp_iso") if newest_first else None

        return {
            "decisions": newest_first,
            "count_24h": count_24h,
            "last_action_at_iso": last_action_at_iso,
        }

    def _build_entity_map(self, config: dict[str, str] | None) -> dict[str, str]:
        """Build entity mapping from config keys to battery strategy keys."""
        if not config:
            return {}
        key_map = {
            CONF_ENERGY_SOLAR_ENTITY: "solar_production",
            CONF_ENERGY_GRID_ENTITY: "grid_consumption",
            CONF_ENERGY_BATTERY_SOC_ENTITY: "battery_soc",
            CONF_ENERGY_BATTERY_POWER_ENTITY: "battery_power",
            CONF_ENERGY_BATTERY_CAPACITY_ENTITY: "battery_capacity",
            CONF_ENERGY_NET_POWER_ENTITY: "net_power",
            CONF_ENERGY_STORAGE_MODE_ENTITY: "storage_mode",
            CONF_ENERGY_RESERVE_SOC_ENTITY: "reserve_soc_number",
            CONF_ENERGY_GRID_ENABLED_ENTITY: "grid_enabled",
            CONF_ENERGY_CHARGE_FROM_GRID_ENTITY: "charge_from_grid",
            # v5.15.x — cloud verification oracles (empty → surface's
            # verification is disabled; logged once at INFO by
            # WriteVerifier). Fix-up A-LOW-1: use CONF_* imports.
            CONF_ENERGY_CLOUD_RESERVE_ORACLE_ENTITY: "cloud_reserve_oracle",
            CONF_ENERGY_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY: (
                "cloud_charge_from_grid_oracle"
            ),
            CONF_ENERGY_CLOUD_STORAGE_MODE_ORACLE_ENTITY: (
                "cloud_storage_mode_oracle"
            ),
            CONF_ENERGY_CLOUD_BATTERY_SOC_FALLBACK_ENTITY: "battery_soc_cloud",
            # EC-HOUSE-ENTITY-DEFAULTS-1 fix-up: last-successful-update stamp.
            CONF_ENERGY_CLOUD_LAST_SUCCESS_ENTITY: "cloud_last_success",
            # EC-DEGRADED-DATA-POLICY-1 D1 — optional stream tier wiring.
            CONF_ENERGY_STREAM_BATTERY_SOC_ENTITY: "battery_soc_stream",
            CONF_ENERGY_STREAM_COWITNESS_ENTITY: "stream_cowitness",
            CONF_ENERGY_SOLCAST_TODAY_ENTITY: "solcast_today",
            CONF_ENERGY_SOLCAST_REMAINING_ENTITY: "solcast_remaining",
            CONF_ENERGY_SOLCAST_TOMORROW_ENTITY: "solcast_tomorrow",
            CONF_ENERGY_WEATHER_ENTITY: "weather",
        }
        result = {}
        for conf_key, strategy_key in key_map.items():
            if conf_key in config:
                result[strategy_key] = config[conf_key]
        # H1 (2026-07-13): cloud oracle DEFAULTS. Cloud-first battery
        # writes are the system's write topology; when the operator has
        # not explicitly wired a cloud oracle in the Cloud Verification
        # section, populate the entity map with the well-known
        # enphase_ev IQ_* entity ids so writes still route to the cloud
        # leg. Tests that only configure the local entity get None and
        # naturally fall back to local (the _cloud_write_target contract).
        from .energy_const import (
            DEFAULT_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY,
            DEFAULT_CLOUD_RESERVE_ORACLE_ENTITY,
            DEFAULT_CLOUD_STORAGE_MODE_ORACLE_ENTITY,
        )
        result.setdefault(
            "cloud_charge_from_grid_oracle",
            DEFAULT_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY,
        )
        result.setdefault(
            "cloud_reserve_oracle",
            DEFAULT_CLOUD_RESERVE_ORACLE_ENTITY,
        )
        result.setdefault(
            "cloud_storage_mode_oracle",
            DEFAULT_CLOUD_STORAGE_MODE_ORACLE_ENTITY,
        )
        return result

    async def async_setup(self) -> None:
        """Set up the energy coordinator — start decision timer."""
        from datetime import timedelta
        from homeassistant.util import dt as dt_util

        # Cancel existing timer if re-entering (disable/enable cycle)
        if self._decision_timer_unsub is not None:
            self._decision_timer_unsub()
            self._decision_timer_unsub = None

        # v3.21.0 D1: Sequential DB restore with 15s timeout
        # Review fix: keep sequential (avoids concurrent DB/shared-state contention)
        # but add timeout so locked DB doesn't hang coordinator startup
        now = dt_util.now()
        # CF-9 fix-up: attach _db to the solar-follow controller OUTSIDE
        # the wait_for so a restore-timeout does not leave _db=None
        # (which no-ops persist for the entire session, and combined with
        # the pre-fix _did_boot_reconcile=True default disabled the
        # un-throttle backstop). With _db attached first, _persist works
        # and the backstop's default-False lets it fire on the first tick.
        if self._solar_follow is not None:
            try:
                self._solar_follow._db = (
                    self.hass.data.get("universal_room_automation", {}).get("database")
                )
            except Exception:  # noqa: BLE001
                pass
        # EC-DB-RESTORE-TIMEOUT-1: per-step timeouts live inside
        # _restore_all_sequential (one stalled step no longer cancels the
        # rest of the chain); skipped steps are retried once after start.
        await self._restore_all_sequential(now)
        self._schedule_restore_retry()
        await self._prime_buffer_need_forecast(now)

        # Start periodic decision cycle
        self._decision_timer_unsub = async_track_time_interval(
            self.hass,
            self._async_decision_cycle,
            timedelta(minutes=self._decision_interval),
        )
        # Timer managed separately via _decision_timer_unsub — do NOT add to
        # _unsub_listeners to avoid double-unsubscribe in async_teardown

        # EC-SHUTDOWN-SAVE-AFTER-WRITER-CLOSED-1: persist in HA Stage 1.
        self._register_stop_save_job()

        # SolarFollowController D1 — register the 60s modulation tick AFTER
        # _restore_all_sequential has hydrated _original_amps/_touched.
        # Extracted to a helper so the wire-in has a call-neuter-anchored
        # test (E1 in review C's untested-sites list — the recurring
        # wire-in-anchor failure). Deleting the call BELOW OR deleting the
        # method body both make test_e1_wire_in_registers_tick fail.
        self._register_solar_follow_timer()

        # EV-L1-CHARGING-STATUS-1 D3: self-check stamps for the L1 circuit.
        # Display only, so a failure here must never stop energy setup.
        try:
            self._register_l1_circuit_listener()
        except Exception:  # noqa: BLE001
            _LOGGER.warning("L1 circuit listener setup failed", exc_info=True)

        # v3.22.0 D2: Subscribe to safety hazard signals
        self._unsub_listeners.append(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_SAFETY_HAZARD,
                self._handle_safety_hazard,
            )
        )

        # EC-OUTAGE-LEDGER D-L2(i): arm the cloud-calendar sweep (first run
        # OUTAGE_SWEEP_INITIAL_DELAY_S after setup, then every
        # OUTAGE_SWEEP_INTERVAL_H). Idempotent; cancelled in async_teardown.
        self._arm_outage_ledger()

        # OC Phase 5 Pillar A: subscribe to SIGNAL_OPTIMIZER_INTENT so this
        # coordinator gets a chance to veto an Optimizer-proposed actuation
        # before it dispatches. Bug Class #50 guardrail — store the unsub on
        # ``_unsub_listeners`` and guard against double-subscribe on re-setup.
        if self._optimizer_intent_unsub is None:
            self._optimizer_intent_unsub = async_dispatcher_connect(
                self.hass,
                SIGNAL_OPTIMIZER_INTENT,
                self._on_optimizer_intent,
            )
            self._unsub_listeners.append(self._optimizer_intent_unsub)

        # v5.17.3 D1: arm the TOU boundary-aligned point-in-time listener.
        # Must be armed BEFORE the initial evaluation so a boundary that
        # happens to be imminent still fires at wall-clock, not periodic
        # cadence.
        self._arm_tou_boundary_listener()

        # Run initial evaluation
        await self._async_decision_cycle()

        _LOGGER.info(
            "Energy Coordinator started (interval=%dmin, reserve=%d%%)",
            self._decision_interval,
            self._battery.reserve_soc,
        )

        # v4.7.x D2: signal EC-ready so sub-switches can complete deferred
        # restore if the timer-based retry chain was exhausted before this
        # point.  Mirrors SIGNAL_NM_READY / SIGNAL_BAYESIAN_READY pattern.
        try:
            from homeassistant.helpers.dispatcher import dispatcher_send
            from .signals import SIGNAL_ENERGY_COORDINATOR_READY
            dispatcher_send(self.hass, SIGNAL_ENERGY_COORDINATOR_READY)
            _LOGGER.debug("SIGNAL_ENERGY_COORDINATOR_READY dispatched")
        except Exception:
            _LOGGER.debug(
                "SIGNAL_ENERGY_COORDINATOR_READY dispatch failed (non-fatal)",
                exc_info=True,
            )

        # v5.14.1 SPAN scope migration re-pass — boot-ordering resilience.
        #
        # Root cause (live-repro 2026-07-11): ``SPANCircuitMonitor
        # .discover_circuits()`` is guarded by ``_discovered`` and runs
        # ONCE inside ``_restore_all_sequential`` during coordinator
        # setup, which typically fires BEFORE the ``span_panel``
        # integration has populated ``hass.states``. When that happens
        # the discovery scan matches zero circuits, ``uid_to_entity`` /
        # ``friendly_to_entity`` are empty, and every friendly-scoped
        # legacy row falls into ``mig_unmatched_left`` and is left in
        # place. The v5.13.1 resumable migration removed the sentinel
        # gate but had nothing to re-run against because the cached
        # discovery result was empty AND never refreshed. Result:
        # friendly-scoped rows persist across every restart.
        #
        # Fix: after ``EVENT_HOMEASSISTANT_STARTED`` (when span_panel is
        # up), force a fresh discovery + re-run the existing (idempotent,
        # transactional) migration path. Guarded by a cheap SQL check so
        # steady-state boots (no unmigrated rows left) do nothing.
        try:
            _ha_running = bool(getattr(self.hass, "is_running", False))
        except Exception:  # noqa: BLE001
            _ha_running = False
        if _ha_running:
            # Reload path — HA is already up. Do the re-pass inline once,
            # cheap-check first so we don't burn a migration for no reason.
            # v5.14.1 review MED-1: track the task so teardown cancels it
            # (Bug Class #50 — untracked task racing a new instance).
            _repass_task = self.hass.async_create_task(
                self._span_scope_migration_repass("reload")
            )
            self._unsub_listeners.append(_repass_task.cancel)
        else:
            try:
                from homeassistant.const import EVENT_HOMEASSISTANT_STARTED  # noqa: PLC0415
            except Exception:  # noqa: BLE001
                EVENT_HOMEASSISTANT_STARTED = "homeassistant_started"

            async def _on_started(_event):
                # Fired listen_once: drop its handle so teardown does not
                # unsubscribe it a second time (EC-DB-RESTORE-TIMEOUT-1 B-LOW).
                if _unsub_started in self._unsub_listeners:
                    self._unsub_listeners.remove(_unsub_started)
                await self._span_scope_migration_repass("post_started")

            try:
                _unsub_started = self.hass.bus.async_listen_once(
                    EVENT_HOMEASSISTANT_STARTED, _on_started,
                )
                # Bug Class #50: track for teardown.
                self._unsub_listeners.append(_unsub_started)
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "Energy: failed to register SPAN scope migration "
                    "re-pass listener",
                    exc_info=True,
                )

    async def _span_scope_migration_repass(self, trigger: str) -> None:
        """Post-STARTED SPAN scope migration re-pass (v5.14.1).

        Cheap SQL predicate first: are there any circuit_power rows whose
        scope is NOT already a live unique_id (i.e. still shaped like a
        friendly_name or entity_id)? If none, skip. Otherwise force a
        fresh ``discover_circuits(force=True)`` (span_panel is now up so
        the registry lookup + state scan will resolve the circuits that
        were invisible at setup) and re-run ``_restore_energy_baselines``
        — the migration is per-row idempotent + transactional so the
        already-v2 rows short-circuit and the previously-unmatched
        friendly/entity_id rows finally migrate.
        """
        # v5.14.1 review MED-2 + LOW: at most ONE re-pass per process.
        # Steady-state cost is therefore one COUNT query + one read-only
        # attach scan per boot (no writes — sentinel and rewrites are
        # gated), NOT "a no-op": stated honestly because migrated shapes
        # (span_* uids, extras uids) cannot be reliably distinguished
        # from unmigrated scopes by SQL shape alone.
        if getattr(self, "_span_repass_done", False):
            _LOGGER.debug(
                "SPAN scope migration re-pass (%s): already ran this "
                "process — skip", trigger,
            )
            return
        self._span_repass_done = True
        import aiosqlite
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            # Predicate: any non-v2 circuit_power rows left?
            async with aiosqlite.connect(db.db_file, timeout=10.0) as conn:
                await conn.execute("PRAGMA busy_timeout=10000")
                cursor = await conn.execute(
                    "SELECT COUNT(*) FROM metric_baselines "
                    "WHERE coordinator_id='energy' "
                    "AND metric_name='circuit_power'"
                )
                row = await cursor.fetchone()
                total = int(row[0]) if row else 0
            if total == 0:
                _LOGGER.debug(
                    "SPAN scope migration re-pass (%s): no circuit_power "
                    "rows — skip", trigger,
                )
                return
            # Force fresh discovery so span_panel entities that weren't in
            # hass.states at setup are now picked up.
            try:
                pre = len(self._circuits._circuits)
                new_count = self._circuits.discover_circuits(force=True)
                _LOGGER.info(
                    "SPAN scope migration re-pass (%s): rediscovery "
                    "%d → %d circuits",
                    trigger, pre, new_count,
                )
            except Exception as e:  # noqa: BLE001
                _LOGGER.warning(
                    "SPAN scope migration re-pass (%s): rediscovery "
                    "failed: %s", trigger, e,
                )
                return
            # Re-run the migration — idempotent + transactional.
            await self._restore_energy_baselines()
        except Exception as e:  # noqa: BLE001
            _LOGGER.warning(
                "SPAN scope migration re-pass (%s) failed: %s", trigger, e,
            )

    async def evaluate(
        self,
        intents: list[Intent],
        context: dict[str, Any],
    ) -> list[CoordinatorAction]:
        """Evaluate intents and return battery/energy actions.

        The Energy Coordinator primarily runs on its own timer, but also
        responds to broadcast intents (e.g., house state changes).
        """
        actions: list[CoordinatorAction] = []

        # Check for TOU period transition
        new_period = self._tou.check_period_transition()
        if new_period is not None:
            self._tou_transition_count += 1
            _LOGGER.info("TOU transition detected: now %s", new_period)
            # EC-OBSERVATION-MODE-RESERVE-BYPASS-1 (D1): observation mode
            # means compute-only. The actions returned here are executed by
            # CoordinatorManager unconditionally, so skip the battery
            # re-evaluation (and its CFG ledger stamp + DEFERRED reserve
            # row) entirely. The period is still consumed above; the timer
            # tick recomputes the decision state every cycle.
            if self._observation_mode:
                _LOGGER.debug(
                    "Energy: TOU transition to %s — battery actions "
                    "suppressed by observation mode", new_period,
                )
                return actions
            # Re-evaluate battery on TOU transition
            battery_actions = await self._evaluate_battery()
            actions.extend(battery_actions)

        return actions

    # ------------------------------------------------------------------
    # v3.22.0 D2: Safety hazard signal handler
    # ------------------------------------------------------------------

    @callback
    def _handle_safety_hazard(self, hazard: Any) -> None:
        """Handle safety hazard signal — trigger emergency load shed on critical.

        v3.22.0 D2: Cross-coordinator response to SIGNAL_SAFETY_HAZARD.
        Gated by CONF_ENERGY_ON_HAZARD_SHED_LOADS config toggle.
        Sets _load_shedding_active_level to max (all tiers shed).
        """
        if not self._enabled:
            return
        if self._observation_mode:
            _LOGGER.debug("Energy: Safety hazard received — suppressed by observation mode")
            return

        # Extract hazard fields with safe defaults
        if hazard is None:
            return
        if isinstance(hazard, dict):
            severity = hazard.get("severity", "")
            hazard_type = hazard.get("hazard_type", "")
        elif hasattr(hazard, "severity"):
            severity = getattr(hazard, "severity", "")
            hazard_type = getattr(hazard, "hazard_type", "")
        else:
            return

        if severity != "critical":
            return

        from ..const import CONF_ENERGY_ON_HAZARD_SHED_LOADS

        if self._get_signal_config(CONF_ENERGY_ON_HAZARD_SHED_LOADS):
            max_level = len(LOAD_SHEDDING_PRIORITY)
            _LOGGER.warning(
                "Energy: Safety hazard %s/%s — emergency load shed to level %d",
                hazard_type, severity, max_level,
            )
            # Set to max level — all load categories shed
            # Fix-up 2 item 4: stamp the hazard shed so a battery-absent
            # `none` house holds it (instead of the next tick's `none`
            # release undoing it) for HAZARD_SHED_HOLD_NO_RATE_PLAN_S.
            import time as _time_h
            self._hazard_shed_at = _time_h.monotonic()
            old_level = self._load_shedding_active_level
            self._load_shedding_active_level = max_level
            # Execute shed actions for any levels not already active
            for level_idx in range(old_level, max_level):
                target = LOAD_SHEDDING_PRIORITY[level_idx]
                self._execute_shed_action(target, activate=True)
        else:
            _LOGGER.info(
                "Energy: Safety hazard %s/%s — would trigger emergency load shed "
                "(disabled by config)",
                hazard_type, severity,
            )

    async def _restore_all_sequential(self, now) -> None:
        """Run all DB restore methods sequentially, each with its own timeout.

        Sequential to avoid concurrent DB access and shared-state contention.
        Each method has its own try/except so one failure doesn't block others.

        EC-DB-RESTORE-TIMEOUT-1: was ONE asyncio.wait_for(15 s) around the
        whole chain, so a stall in step N cancelled steps N+1..14 (2 of 17
        restarts zeroed today's import/cost). Now each step gets
        EC_RESTORE_STEP_TIMEOUT_S (clipped to what is left of
        EC_RESTORE_TOTAL_BUDGET_S); a step that times out, or is reached
        after the budget is spent, is logged and appended to
        ``self._restore_skipped`` and the chain continues.
        """
        import time as _time
        from .energy_const import (
            EC_RESTORE_STEP_TIMEOUT_S,
            EC_RESTORE_TOTAL_BUDGET_S,
        )
        # Entry reset: skipped list describes THIS pass only.
        self._restore_skipped = []
        started = _time.monotonic()
        for name, factory in self._restore_steps(now):
            remaining = EC_RESTORE_TOTAL_BUDGET_S - (_time.monotonic() - started)
            if remaining <= 0:
                _LOGGER.warning(
                    "Energy DB restore: total budget %.1fs spent, step %r "
                    "not run at boot",
                    EC_RESTORE_TOTAL_BUDGET_S, name,
                )
                self._restore_skipped.append(name)
                continue
            budget = min(EC_RESTORE_STEP_TIMEOUT_S, remaining)
            try:
                await asyncio.wait_for(factory(), timeout=budget)
            except asyncio.TimeoutError:
                if name in self._RESTORE_IMMEDIATE_RETRY and await (
                    self._immediate_restore_retry(
                        name, factory, budget,
                        EC_RESTORE_STEP_TIMEOUT_S,
                        EC_RESTORE_TOTAL_BUDGET_S
                        - (_time.monotonic() - started),
                    )
                ):
                    continue
                _LOGGER.warning(
                    "Energy DB restore step %r timed out after %.1fs — "
                    "continuing with the remaining steps",
                    name, budget,
                )
                self._restore_skipped.append(name)
        # Review B-MED: save_power_profiles DELETEs the whole table before
        # inserting, so saving the (empty/partial) in-memory profiles before
        # they were restored would destroy the stored history. Block saves
        # until a restore of power_profiles succeeds (retry clears it).
        self._power_profiles_save_blocked = (
            "power_profiles" in self._restore_skipped
        )
        if self._restore_skipped:
            _LOGGER.warning(
                "Energy DB restore skipped steps at boot: %s",
                self._restore_skipped,
            )

    # Steps that get ONE immediate second attempt inside setup (before the
    # first decision cycle). midnight_snapshot: it cannot be retried after
    # start (see _RESTORE_RETRY_SAFE), and losing it zeroes today's
    # import/cost until midnight.
    _RESTORE_IMMEDIATE_RETRY: frozenset[str] = frozenset({"midnight_snapshot"})

    async def _immediate_restore_retry(
        self, name, factory, first_budget, step_timeout, remaining,
    ) -> bool:
        """Second in-setup attempt, bounded by the remaining total budget.

        Returns True when it succeeded. Logs a WARNING with the outcome.
        """
        if remaining <= 0:
            _LOGGER.warning(
                "Energy DB restore step %r timed out after %.1fs; no budget "
                "left for an immediate retry", name, first_budget,
            )
            return False
        budget = min(step_timeout, remaining)
        try:
            await asyncio.wait_for(factory(), timeout=budget)
        except asyncio.TimeoutError:
            _LOGGER.warning(
                "Energy DB restore step %r timed out after %.1fs; immediate "
                "retry also timed out after %.1fs", name, first_budget, budget,
            )
            return False
        _LOGGER.warning(
            "Energy DB restore step %r timed out after %.1fs; immediate "
            "retry succeeded", name, first_budget,
        )
        return True

    def _restore_steps(self, now) -> list[tuple[str, Any]]:
        """Ordered (name, coroutine-factory) list of the boot restore steps."""
        return [
            ("cycle", lambda: self._restore_cycle_from_db(now)),
            ("accuracy", self._restore_accuracy_from_db),
            ("peak_import", self._restore_peak_import_history),
            ("temp_regression", self._fit_temp_regression),
            ("evse", self._restore_evse_state),
            ("circuit", self._restore_circuit_state),
            ("energy_baselines", self._restore_energy_baselines),
            ("consumption_history", self._restore_consumption_history),
            ("power_profiles", self._restore_power_profiles),
            ("midnight_snapshot", self._restore_midnight_snapshot),
            ("envoy_cache", self._restore_envoy_cache),
            ("load_shedding_level", self._restore_load_shedding_level),
            ("solar_follow_state", self._restore_solar_follow_state),
            ("bill_forecast_ledger", self._restore_bill_forecast_ledger),
        ]

    # EC-DB-RESTORE-TIMEOUT-1: steps that are safe to re-run after HA has
    # started, i.e. after the first decision cycle(s) ran. Excluded (boot-only)
    # and why:
    #   evse                 -- control ownership (pause sets, DP carrier,
    #                           force-charge, LKG); ticks have re-derived it
    #                           live, re-imposing stale owners would fight them.
    #   circuit              -- was_loaded/zero_since/alerted are updated per
    #                           tick; overwriting them can raise or mask alerts.
    #   midnight_snapshot    -- when it is skipped, _last_reset_date is "" and
    #                           the first decision cycle (inside async_setup)
    #                           runs the day-rollover branch, which re-seeds the
    #                           snapshots and SAVES a new midnight row over the
    #                           DB one. A late retry would read that row back
    #                           (useless) and overwrite billing accrued since
    #                           boot. Boot-only; gets its own step timeout now.
    #   envoy_cache          -- boot fallback for a slow Envoy; live values win.
    #   load_shedding_level  -- live state is authority post-restart (its own
    #                           docstring); escalation ticks have moved on.
    #   solar_follow_state   -- must run before the 60 s tick registers
    #                           (INV-SF-3); late it would clobber live amps.
    _RESTORE_RETRY_SAFE: frozenset[str] = frozenset({
        "cycle", "accuracy", "peak_import", "temp_regression",
        "energy_baselines", "consumption_history", "power_profiles",
        "bill_forecast_ledger",
    })

    def _schedule_restore_retry(self) -> None:
        """Arm the one-shot retry of boot-skipped restore steps.

        Same shape as the SPAN scope re-pass: HA already running (reload) ->
        tracked task now; otherwise a listen_once on EVENT_HOMEASSISTANT_STARTED.
        Both handles go on ``_unsub_listeners`` so teardown cancels them.
        """
        if not getattr(self, "_restore_skipped", None):
            return
        try:
            _ha_running = bool(getattr(self.hass, "is_running", False))
        except Exception:  # noqa: BLE001
            _ha_running = False
        if _ha_running:
            task = self.hass.async_create_task(
                self._retry_skipped_restores("reload")
            )
            self._unsub_listeners.append(task.cancel)
            return
        try:
            from homeassistant.const import EVENT_HOMEASSISTANT_STARTED  # noqa: PLC0415
        except Exception:  # noqa: BLE001
            EVENT_HOMEASSISTANT_STARTED = "homeassistant_started"

        handle: list = []

        async def _on_started(_event):
            # Review B-LOW: a fired listen_once must not be unsubscribed
            # again at teardown; drop its handle first.
            for h in handle:
                if h in self._unsub_listeners:
                    self._unsub_listeners.remove(h)
            await self._retry_skipped_restores("post_started")

        try:
            unsub = self.hass.bus.async_listen_once(
                EVENT_HOMEASSISTANT_STARTED, _on_started,
            )
            handle.append(unsub)
            self._unsub_listeners.append(unsub)
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "Energy: failed to register restore retry listener",
                exc_info=True,
            )

    async def _retry_skipped_restores(self, trigger: str) -> None:
        """Re-run the boot-skipped restore steps once (retry-safe ones only).

        Each step keeps its per-step timeout. Retry variants that protect
        values accrued since boot:
          cycle        -> billing.reseed_cycle (DB full days + today so far),
                          not update_from_db (which would drop since-boot
                          accrual from the cycle totals).
          peak_import  -> only when nothing was recorded since boot (the
                          hourly save may already have replaced the DB list).
          bill_forecast_ledger -> only if the lazy refresh retry has not
                          already loaded it.
        """
        from .energy_const import EC_RESTORE_STEP_TIMEOUT_S
        skipped = list(getattr(self, "_restore_skipped", None) or [])
        self._restore_skipped = []
        if not skipped:
            return
        from homeassistant.util import dt as dt_util
        now = dt_util.now()
        steps = dict(self._restore_steps(now))
        steps["cycle"] = lambda: self._reseed_cycle_after_boot(now)
        outcome: dict[str, str] = {}
        for name in skipped:
            if name not in self._RESTORE_RETRY_SAFE:
                outcome[name] = "excluded (boot-only)"
                continue
            if name == "peak_import" and self._peak_import_history:
                outcome[name] = "skipped (readings accrued since boot)"
                continue
            if name == "bill_forecast_ledger" and getattr(
                self, "_bill_ledger_ready", False
            ):
                outcome[name] = "skipped (already loaded)"
                continue
            try:
                await asyncio.wait_for(
                    steps[name](), timeout=EC_RESTORE_STEP_TIMEOUT_S,
                )
                outcome[name] = "ok"
                if name == "power_profiles":
                    self._power_profiles_save_blocked = False
            except asyncio.TimeoutError:
                outcome[name] = "timed out again"
            except Exception as e:  # noqa: BLE001
                outcome[name] = f"failed: {e}"
        _LOGGER.warning(
            "Energy DB restore retry (%s): %s", trigger, outcome,
        )

    async def _reseed_cycle_after_boot(self, now) -> None:
        """Late cycle restore: DB full days + today's in-memory accrual."""
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        cycle_start = self._billing._get_cycle_start(now).isoformat()
        cycle_end = now.date().isoformat()
        cycle_data = await db.get_energy_daily_for_cycle(cycle_start, cycle_end)
        self._billing.reseed_cycle(cycle_data)
        # reseed_cycle does not key the cycle; without a key the next
        # _check_cycle_reset would zero the totals just reseeded.
        if self._billing._cycle_start_date != cycle_start:
            self._billing._cycle_start_date = cycle_start

    def _register_solar_follow_timer(self) -> None:
        """Register the SolarFollowController 60s modulation tick.

        Extracted from async_setup so the wire-in has a call-neuter-
        detectable anchor (E1). Called ONCE from async_setup after DB
        restore. Store the unsub separately (same discipline as
        _decision_timer_unsub) so async_teardown cancels it before
        verify handles are cancelled.
        """
        if self._solar_follow is None:
            return
        from datetime import timedelta
        from .energy_const import SOLAR_FOLLOW_TICK_S
        self._solar_follow_timer_unsub = async_track_time_interval(
            self.hass,
            self._solar_follow._tick,  # noqa: SLF001 — wire-in call site
            timedelta(seconds=SOLAR_FOLLOW_TICK_S),
        )

    async def _restore_solar_follow_state(self) -> None:
        """SolarFollowController D1.7 restore — MUST run before the timer
        registers so the first tick observes the persisted _original_amps
        and _touched blobs (INV-SF-3, D1.6 backstop).
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if self._solar_follow is None:
            return
        # Attach db so _persist can write on mutation, then restore.
        self._solar_follow._db = db  # noqa: SLF001
        try:
            await self._solar_follow.async_restore()
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "solar-follow restore raised (swallowed)", exc_info=True,
            )

    async def _restore_cycle_from_db(self, now) -> None:
        """Restore billing cycle totals from DB on startup."""
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        cycle_start = self._billing._get_cycle_start(now).isoformat()
        cycle_end = now.date().isoformat()
        try:
            cycle_data = await db.get_energy_daily_for_cycle(cycle_start, cycle_end)
            self._billing.update_from_db(cycle_data)
        except Exception as e:
            _LOGGER.warning("Could not restore billing cycle from DB: %s", e)

    async def _restore_accuracy_from_db(self) -> None:
        """Restore forecast accuracy history from DB on startup.

        Filters out rows with implausible consumption (< 10 kWh) which
        are artifacts of the net-consumption CT bug (pre-v3.14.0).
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            rows = await db.get_energy_daily_recent(days=30)
            if rows:
                clean_rows = [
                    r for r in rows
                    if r.get("consumption_kwh") is not None
                    and r["consumption_kwh"] >= 10.0
                ]
                if clean_rows:
                    self._accuracy.restore_from_db(clean_rows)
                    self._predictor._adjustment_factor = (
                        self._accuracy.get_adjustment_factor()
                    )
                if len(clean_rows) < len(rows):
                    _LOGGER.info(
                        "Filtered %d implausible energy_daily rows (consumption < 10 kWh)",
                        len(rows) - len(clean_rows),
                    )
        except Exception as e:
            _LOGGER.warning("Could not restore accuracy from DB: %s", e)

    async def _restore_peak_import_history(self) -> None:
        """Restore peak import readings from DB.

        The learned threshold is recomputed from readings on the first
        decision cycle, so only the raw readings need restoration.
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            readings = await db.get_peak_import_history()
            if readings:
                self._peak_import_history = readings
                _LOGGER.info(
                    "Restored %d peak import readings from DB", len(readings),
                )
        except Exception as e:
            _LOGGER.warning("Could not restore peak import history from DB: %s", e)

    async def _save_peak_import_history(self) -> None:
        """Persist peak import readings to DB."""
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            await db.save_peak_import_history(self._peak_import_history)
        except Exception as e:
            _LOGGER.warning("Could not save peak import history to DB: %s", e)

    async def _restore_evse_state(self) -> None:
        """Restore EVSE paused/excess-solar state from DB after restart.

        v<next> WS1 D1.1-D1.4:
        - Adds 10h staleness guard on both `evse_state` rows and the KV reads
          (rows older than 10h are skipped — Bug Class #10 bounded).
        - Restores three new KV keys: `ev_force_charge_until` (canonical
          force-charge expiry, parsed via `dt_util.parse_datetime` — Bug
          Class #13/#21), `evse_fill_priority_paused`, `evse_arbitrage_paused`,
          and the new `evse_proactive_offpeak_holds` intent-state set.
        - Switch RestoreEntity path (`switch.py:802-854`) remains a fast-path
          for entity-attribute round-trip; on conflict the KV value wins
          (KV is canonical) — runs AFTER the existing pause-set restores so
          observation-mode bookkeeping isn't disturbed.
        """
        from homeassistant.util import dt as dt_util
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            # 10h staleness guard — bounds restored intent vs a multi-day outage
            STALE_MAX_AGE_HOURS = 10.0
            states = await db.restore_evse_state(max_age_hours=STALE_MAX_AGE_HOURS)
            valid_evse_ids = set(self._ev._evse.keys())
            for evse_id, state in states.items():
                if evse_id not in valid_evse_ids:
                    _LOGGER.debug(
                        "Skipping stale EVSE ID from DB restore: %s", evse_id
                    )
                    continue
                if state.get("paused_by_energy"):
                    # Fix 3 (A-MED-2 / C-HIGH-2): re-add UNCONDITIONALLY.
                    # The prior skip-guard left a physically-off device
                    # with no owner and a dead ensure-on (nothing knew to
                    # turn it back on). Under Fix 3 the always-on
                    # `release_all_tou` path (energy.py:~3080) drains the
                    # set AND issues a compensating turn_on on the FIRST
                    # tick when the toggle is OFF, restoring restart-
                    # consistent behavior with in-session toggle-off.
                    self._ev._paused_by_us.add(evse_id)
                if state.get("excess_solar_active"):
                    self._ev._excess_solar_active.add(evse_id)
            # Restore grid cap + battery drain state from key-value store.
            # v<next> WS1: all KV reads now route through the age-aware DAO
            # so a stale row from yesterday can't seed today's intent.
            # F3 (review): grid_cap/drain sets are re-derived from live
            # inputs every tick (`determine_actions` / `_update_battery_drain`
            # / grid-cap evaluation), so the 10h staleness gate here is
            # defense-in-depth (safe — fresh inputs overwrite within one
            # decision cycle even if staleness gating let a stale row leak).
            # Phase-2 refactor + phase-3 C-HIGH-1: registry-driven list
            # restores extracted to `_restore_registry_owner_lists` so the
            # persistence oracle drives the exact production reader.
            await self._restore_registry_owner_lists(
                db, STALE_MAX_AGE_HOURS, valid_evse_ids,
            )
            # Fix-up D-CRIT-2 (Batch 1) — restore the persisted epoch AND
            # mark the guard pre-engaged when the pause set is non-empty.
            # Without the pre-engaged flag, the fresh debounce would
            # gate `_blind_window_guard_engaged` False for the entire
            # `CONF_BLIND_WINDOW_ENTRY_DEBOUNCE_S` window post-restart, and
            # the else-branch (even after the D-CRIT-2 narrowing) would
            # briefly leave the pause set unclaimed by any current logic —
            # producing exactly the blind ensure-on flap the fix-up targets.
            if self._ev._paused_by_blind_window:
                bw_epoch_iso = await db.restore_energy_state_with_age(
                    "evse_blind_window_epoch_started_at",
                    max_age_hours=STALE_MAX_AGE_HOURS,
                )
                epoch_dt = None
                if bw_epoch_iso:
                    try:
                        epoch_dt = dt_util.parse_datetime(bw_epoch_iso)
                        if epoch_dt is not None and epoch_dt.tzinfo is None:
                            epoch_dt = epoch_dt.replace(tzinfo=dt_util.UTC)
                    except (ValueError, TypeError):
                        epoch_dt = None
                if epoch_dt is None:
                    # Missing/unparseable persisted epoch — anchor to now().
                    # The pause set proves the guard engaged pre-restart;
                    # losing epoch precision costs at most one max-defer
                    # window's worth of extension, not correctness.
                    epoch_dt = dt_util.utcnow()
                self._ev.mark_pre_engaged_from_restore(epoch_dt)
                _LOGGER.info(
                    "blind-window guard: pre-engaged from restore "
                    "(paused_set=%s, epoch=%s)",
                    sorted(self._ev._paused_by_blind_window),
                    epoch_dt.isoformat(),
                )
            # evse-charge-onset Rev 6 - session anchor RETIRED (D-B).
            # The bounded-window predicate computes hold state from
            # `now` + onset alone; no anchor to restore, no KV read,
            # no unguarded `.isoformat()` on None (was B-HIGH-1 /
            # C-HIGH-1 crash surface aborting the rest of
            # `_restore_evse_state` incl. the DP carrier).
            # v<next> WS1 D1.1: Restore force-charge expiry from canonical KV.
            # F8 (review): Switch RestoreEntity (`switch.py:802-854`) is the
            # fresher fast-path (~15s attribute flush) and wins when present;
            # this KV is the durable fallback for when the switch attribute
            # is missing/unserializable. Restore ordering does NOT change at
            # runtime; the doc-vs-code mismatch was in the planning text.
            # MUST use dt_util.parse_datetime (Bug Class #13/#21) — not
            # datetime.fromisoformat which would mis-handle naive timestamps.
            # F1 (review): empty-string sentinel contract — `_save_evse_state`
            # writes "" when the window auto-expires; the `if fc_iso:`
            # truthiness guard below treats "" as falsy (no override applied).
            fc_iso = await db.restore_energy_state_with_age(
                "ev_force_charge_until", max_age_hours=STALE_MAX_AGE_HOURS,
            )
            if fc_iso:
                try:
                    parsed = dt_util.parse_datetime(fc_iso)
                    if parsed is not None:
                        # Ensure tz-aware before compare (defensive)
                        if parsed.tzinfo is None:
                            parsed = parsed.replace(tzinfo=dt_util.UTC)
                        if parsed > dt_util.utcnow():
                            self._ev.set_force_charge_override(parsed)
                except (ValueError, TypeError):
                    _LOGGER.warning(
                        "Could not parse ev_force_charge_until=%r — skipping",
                        fc_iso,
                    )
            # Rider (2026-07-13, B-LOW-2 close): restore write-verification
            # RAM state. Extracted to `_restore_wv_state` for test authority
            # (framing-C C-HIGH-1). Preserves ORIGINAL ISO timestamps
            # (`_last_*_at`, `verified_at`) so age renders honestly and,
            # crucially, so `_check`'s `ledger_at > commanded_at` supersession
            # comparison sees the OLD (restored) ledger_at as strictly less
            # than any FRESH post-boot commanded_at — restored ledger CANNOT
            # false-supersede a fresh check.
            battery = getattr(self, "_battery", None)
            verifier = getattr(self, "_write_verifier", None)
            await self._restore_wv_state(
                db, battery, verifier, STALE_MAX_AGE_HOURS,
            )
            # D5 (blind-window guard): restore the LKG SOC snapshot so a
            # restart mid-outage can keep the envelope alive instead of
            # falling back to fully-blind (SOC=None across all tiers) —
            # that was the 2026-07-20 incident shape. Restore is bounded by
            # `DEFAULT_SOC_LKG_ENVELOPE_MAX_AGE_S` inside the envelope math,
            # so a truly stale snapshot naturally decays to unusable.
            try:
                import json as _json
                lkg_raw = await db.restore_energy_state_with_age(
                    "battery_soc_lkg", max_age_hours=STALE_MAX_AGE_HOURS,
                )
                if lkg_raw and battery is not None:
                    try:
                        snap = _json.loads(lkg_raw)
                    except (ValueError, TypeError):
                        snap = None
                    if snap:
                        battery.restore_lkg_snapshot(snap)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("LKG restore failed (swallowed)", exc_info=True)
            # EC-DEGRADED-DATA-POLICY-1 D1 — stream-tier trust state. A
            # persisted `quarantined` survives restart; a persisted `trusted`
            # restores as `unproven`, and an absent key (or a row older than
            # STALE_MAX_AGE_HOURS, plan review #1 C1-6) keeps the init
            # `unproven` (EC-SOURCE-FAILOVER D2): trust is re-earned against
            # native after every restart.
            # D4 / R2-8 — page latches (own key: persists with D1 dormant).
            for _key, _fn in (
                ("battery_soc_stream_trust", "restore_stream_trust_snapshot"),
                ("ec_untrusted_page_latch", "restore_page_latch_snapshot"),
                # EC strategy revision b1 (review D-LOW-2): R1 latch.
                ("ec_r1_preserve_latch", "restore_r1_latch_snapshot"),
            ):
                try:
                    import json as _json
                    _raw = await db.restore_energy_state_with_age(
                        _key, max_age_hours=STALE_MAX_AGE_HOURS,
                    )
                    _restore = getattr(battery, _fn, None) if battery else None
                    if _raw and _restore is not None:
                        try:
                            _snap = _json.loads(_raw)
                        except (ValueError, TypeError):
                            _snap = None
                        if _snap:
                            _restore(_snap)
                except Exception:  # noqa: BLE001
                    _LOGGER.debug(
                        "%s restore failed (swallowed)", _key, exc_info=True,
                    )
            # LKG wave 1 D2 — restore solar production LKG (mirror of the
            # SOC path). Bounded by DEFAULT_SOLAR_LKG_ENVELOPE_MAX_AGE_S
            # inside the envelope math — a stale-restored snapshot
            # naturally decays to `expired` and the envelope method
            # returns None (pre-D2 binary-None fall-through preserved).
            try:
                import json as _json
                solar_raw = await db.restore_energy_state_with_age(
                    "solar_production_w_lkg",
                    max_age_hours=STALE_MAX_AGE_HOURS,
                )
                if solar_raw and battery is not None:
                    try:
                        s_snap = _json.loads(solar_raw)
                    except (ValueError, TypeError):
                        s_snap = None
                    if s_snap:
                        battery.restore_solar_lkg_snapshot(s_snap)
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "solar LKG restore failed (swallowed)", exc_info=True,
                )
            # Session B1 — drain-precedence carrier restore.
            # `restore_from_blob(raw, now_provider=dt_util.now)` enforces
            # INV-DP2 (expired must_start_by → fresh HOLD_ONLY) and the
            # `DP_TRANSITION_MAX_DURATION_H` age gate on TRANSITIONED
            # rows. On any parse error / stale row / missing blob we fall
            # back to a fresh HOLD_ONLY carrier (initialized in __init__).
            try:
                from .energy_drain_precedence import (
                    DP_KV_KEY as _DP_KV_KEY,
                    restore_from_blob as _dp_restore,
                )
                dp_raw = await db.restore_energy_state_with_age(
                    _DP_KV_KEY, max_age_hours=STALE_MAX_AGE_HOURS,
                )
                if dp_raw:
                    self._dp_carrier = _dp_restore(
                        dp_raw, now_provider=dt_util.now,
                    )
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "drain-precedence carrier restore failed (swallowed)",
                    exc_info=True,
                )
            # B-M1 (fix-up): restore-reconcile for the yield-mid-yield
            # torn-restart shape. Two sibling defects the KV restore
            # cannot self-heal:
            #   (a) Torn write — yield mutated `_paused_by_dp` and
            #       `_excess_solar_active` (in RAM) but crashed BEFORE
            #       `_save_evse_state` flushed both. Restore may bring
            #       an id back in `_paused_by_dp` WITHOUT the excess
            #       claim; peak arrives; only `_excess_solar_active`
            #       members get turned off by the off-conditions branch
            #       → the physically-charging car sails through peak.
            #   (b) Double-membership torn shape — a partial flush left
            #       an id in BOTH sets. Excess wins by design (the yield
            #       intent is fresher); drop the DP membership + "dp"
            #       owner so ownership isn't ambiguous.
            # Runs synchronously post-restore so subsequent decision
            # ticks observe the reconciled state.
            self._reconcile_dp_excess_on_restore()
            if (
                states
                or self._ev._paused_by_grid_cap
                or self._ev._paused_by_battery_drain
                or self._ev._paused_by_fill_priority
                or self._ev._paused_by_arbitrage
                or self._ev._paused_by_dp
                or self._ev._proactive_offpeak_holds
                or self._ev._force_charge_until is not None
            ):
                _LOGGER.info(
                    "Restored EVSE state: paused=%s, excess_solar=%s, "
                    "grid_cap=%s, battery_drain=%s, fill_priority=%s, "
                    "arbitrage=%s, dp=%s, proactive_offpeak_holds=%s, "
                    "force_charge_until=%s",
                    list(self._ev._paused_by_us),
                    list(self._ev._excess_solar_active),
                    list(self._ev._paused_by_grid_cap),
                    list(self._ev._paused_by_battery_drain),
                    list(self._ev._paused_by_fill_priority),
                    list(self._ev._paused_by_arbitrage),
                    list(self._ev._paused_by_dp),
                    list(self._ev._proactive_offpeak_holds),
                    self._ev._force_charge_until.isoformat()
                    if self._ev._force_charge_until else None,
                )
        except Exception as e:
            _LOGGER.warning("Could not restore EVSE state from DB: %s", e)

    async def _save_registry_owner_lists(self, db) -> None:
        """Persist every EV_REGISTRY declaration with `persistence_kind='list'`.

        Extracted from `_save_evse_state` in phase 3 (C-HIGH-1) so the
        production writer can be driven directly by the persistence
        oracle against a KV-capture fake DB. Byte-identical shape to the
        pre-phase-2 hand-rolled `save_energy_state` calls (list of the
        owner set contents, JSON-encoded).
        """
        import json as _json
        from .energy_pool_owners import EV_REGISTRY as _EV_REG
        for _decl in _EV_REG.iter_persisted_lists():
            await db.save_energy_state(
                _decl.persistence_key,
                _json.dumps(list(getattr(self._ev, _decl.attr))),
            )

    async def _restore_registry_owner_lists(
        self, db, stale_max_age_hours: float, valid_evse_ids: set[str],
    ) -> None:
        """Restore every EV_REGISTRY declaration with `persistence_kind='list'`.

        Extracted from `_restore_evse_state` in phase 3 (C-HIGH-1). Per
        declaration:
          * skip on empty/None payload,
          * skip on JSON parse error (D-1 hardening),
          * skip if json.loads returned a non-list — a corrupt row
            (dict / int / null) must not crash the loop OR strand later
            keys behind an unhandled exception.
          * add each id present in `valid_evse_ids` to the owner attr,
          * dispatch the per-declaration `restore_hook`.
        Unknown `restore_hook` values raise (A-LOW-2) — a hook that
        cannot be honored is a latent restart-integrity bug.
        """
        import json as _json
        from .energy_pool_owners import EV_REGISTRY as _EV_REG
        _KNOWN_HOOKS = {
            "none",
            "reinstall_dp_dispatch_owner",
            # `blind_window_epoch_and_pre_engaged` is applied inline in
            # `_restore_evse_state` after this helper returns (the hook
            # body is a once-per-restore block over sibling KV, not a
            # per-id closure). Declared here so the assertion below
            # allows it — the helper itself is a no-op for that hook.
            "blind_window_epoch_and_pre_engaged",
        }
        for _decl in _EV_REG.iter_persisted_lists():
            _payload = await db.restore_energy_state_with_age(
                _decl.persistence_key,
                max_age_hours=stale_max_age_hours,
            )
            if not _payload:
                continue
            try:
                _ids = _json.loads(_payload)
            except (ValueError, TypeError):
                continue
            # D-1: corrupt-KV guard — a dict / int / null payload must
            # not raise inside the per-id loop; skip the key entirely.
            if not isinstance(_ids, list):
                _LOGGER.warning(
                    "restore_owner_lists: %r payload not a list (%s) — "
                    "skipping key",
                    _decl.persistence_key, type(_ids).__name__,
                )
                continue
            if _decl.restore_hook not in _KNOWN_HOOKS:
                # A-LOW-2: unhandled hook = silent contract drift.
                raise AssertionError(
                    f"Unknown restore_hook {_decl.restore_hook!r} on "
                    f"OwnerDeclaration {_decl.name!r}",
                )
            _target: set = getattr(self._ev, _decl.attr)
            for eid in _ids:
                if eid not in valid_evse_ids:
                    continue
                _target.add(eid)
                if _decl.restore_hook == "reinstall_dp_dispatch_owner":
                    # Preserved from B2c-3 H-1 — sticky reversion retry
                    # in `_dp_decision_tick` needs an owner to release;
                    # without this claim the HOLD_ONLY orphan retry
                    # would find nothing to release (INV-DP2 breach).
                    self._ev._claim_pause_dispatch_owner(eid, "dp")

    async def _restore_wv_state(
        self,
        db,
        battery,
        verifier,
        stale_max_age_hours: float,
    ) -> None:
        """Restore write-verification RAM state from KV (extracted for test
        authority — framing-C C-HIGH-1).

        Byte-identical to the pre-extraction inline block:
          - Preserves ORIGINAL ISO timestamps on the commanded ledger
            (`_last_*_at`) so `_check`'s `ledger_at > commanded_at`
            supersession guard treats restored ledger as strictly older
            than any fresh post-boot commanded_at.
          - Only populates battery ledger fields still `None` (no clobber
            of any command already emitted post-boot).
          - Delegates verifier `_records` rehydration to
            `WriteVerifier.restore_records_from_persist`, which itself
            refuses to clobber a fresh post-boot outcome (NO_DATA guard).
          - Uses the same 10h staleness gate applied to sibling EVSE keys.
        """
        import json as _json
        from homeassistant.util import dt as dt_util
        try:
            ledger_json = await db.restore_energy_state_with_age(
                "wv_commanded_ledger", max_age_hours=stale_max_age_hours,
            )
            if ledger_json and battery is not None:
                payload = _json.loads(ledger_json)

                def _parse(x):
                    if not x:
                        return None
                    try:
                        dt = dt_util.parse_datetime(x)
                        if dt is not None and dt.tzinfo is None:
                            dt = dt.replace(tzinfo=dt_util.UTC)
                        return dt
                    except (ValueError, TypeError):
                        return None

                r = payload.get("reserve_soc") or {}
                if battery._last_reserve_level is None and r.get("commanded") is not None:  # noqa: SLF001
                    battery._last_reserve_level = r.get("commanded")  # noqa: SLF001
                    battery._last_reserve_level_at = _parse(r.get("commanded_at"))  # noqa: SLF001
                c = payload.get("charge_from_grid") or {}
                # D-MED-4: a CFG ledger `True` older than
                # CFG_LEDGER_RESTORE_MAX_AGE_H (or with no parseable stamp)
                # is not restored — a stale True would hold EVs (D2b). A
                # `False` holds nothing and is restored as before.
                from .energy_const import CFG_LEDGER_RESTORE_MAX_AGE_H as _cfg_max_h
                _c_at = _parse(c.get("commanded_at"))
                # Review-D L2: `commanded_at` only moves on a value change;
                # a CFG held ON for >12h with fresh re-dispatches is still
                # live. Age-gate on the NEWER of the ledger stamp and the
                # persisted per-dispatch stamp.
                _c_disp_at = _parse(c.get("last_on_dispatch_at"))
                _c_age_at = _c_at
                if _c_disp_at is not None:
                    try:
                        if _c_age_at is None or _c_disp_at > _c_age_at:
                            _c_age_at = _c_disp_at
                    except TypeError:
                        pass
                _c_fresh = True
                if _cfg_max_h > 0 and c.get("commanded") is True:
                    try:
                        _c_fresh = _c_age_at is not None and (
                            (dt_util.utcnow() - _c_age_at).total_seconds()
                            <= _cfg_max_h * 3600
                        )
                    except TypeError:
                        _c_fresh = False
                if (
                    battery._last_charge_from_grid_command is None  # noqa: SLF001
                    and c.get("commanded") is not None
                    and _c_fresh
                ):
                    battery._last_charge_from_grid_command = c.get("commanded")  # noqa: SLF001
                    battery._last_charge_from_grid_command_at = _c_at  # noqa: SLF001
                    if (
                        c.get("commanded") is True
                        and _c_disp_at is not None
                        and getattr(self, "_last_cfg_on_dispatch_at", None) is None
                    ):
                        self._last_cfg_on_dispatch_at = _c_disp_at
                s = payload.get("storage_mode") or {}
                if battery._last_storage_mode_command is None and s.get("commanded") is not None:  # noqa: SLF001
                    battery._last_storage_mode_command = s.get("commanded")  # noqa: SLF001
                    battery._last_storage_mode_command_at = _parse(s.get("commanded_at"))  # noqa: SLF001
                _LOGGER.info(
                    "Rider: restored write-verification commanded "
                    "ledger from KV (reserve=%s@%s, cfg=%s@%s, "
                    "storage=%s@%s)",
                    battery._last_reserve_level,  # noqa: SLF001
                    battery._last_reserve_level_at,  # noqa: SLF001
                    battery._last_charge_from_grid_command,  # noqa: SLF001
                    battery._last_charge_from_grid_command_at,  # noqa: SLF001
                    battery._last_storage_mode_command,  # noqa: SLF001
                    battery._last_storage_mode_command_at,  # noqa: SLF001
                )
            rec_json = await db.restore_energy_state_with_age(
                "wv_verified_records", max_age_hours=stale_max_age_hours,
            )
            if rec_json and verifier is not None:
                try:
                    verifier.restore_records_from_persist(_json.loads(rec_json))
                except Exception:  # noqa: BLE001
                    _LOGGER.debug(
                        "wv verifier restore raised (swallowed)",
                        exc_info=True,
                    )
            # v5.17.1 D2 — restore the arbitrage completed-chunk latch
            # under a boundary-identity staleness check. The plan:
            #   - If persisted boundary datetime has already PASSED
            #     (`boundary_iso <= now`) → DROP the restore. The chunk
            #     it belonged to is over.
            #   - If the current window differs from the persisted one
            #     (e.g. we crossed off_peak entry and `reset_arbitrage_chunk`
            #     already ran, or the schedule changed) → DROP.
            #   - Otherwise repopulate `_arbitrage_chunk_completed=True`
            #     so the first post-boot off_peak tick takes the D1 HOLD
            #     short-circuit rather than draining to the target.
            # Refuses to clobber a FRESH `_arbitrage_chunk_completed=True`
            # already set by a live tick between restart and restore
            # (mirrors wv "restored ≤ fresh" precedence).
            try:
                latch_json = await db.restore_energy_state_with_age(
                    "arbitrage_chunk_latch",
                    max_age_hours=stale_max_age_hours,
                )
                if latch_json and battery is not None:
                    latch_payload = _json.loads(latch_json)
                    completed = bool(latch_payload.get("completed"))
                    boundary_iso = latch_payload.get("boundary_iso")
                    stale = False
                    if not completed:
                        stale = True
                    else:
                        parsed_bnd = (
                            dt_util.parse_datetime(boundary_iso)
                            if boundary_iso else None
                        )
                        if parsed_bnd is None:
                            stale = True
                        else:
                            if parsed_bnd.tzinfo is None:
                                parsed_bnd = parsed_bnd.replace(tzinfo=dt_util.UTC)
                            now_utc = dt_util.utcnow()
                            if parsed_bnd <= now_utc:
                                stale = True
                            else:
                                # Boundary-identity: current live boundary
                                # must match persisted within one hour
                                # (rate table is hour-granular).
                                try:
                                    _live_dt, _, _ = battery._attain_target_boundary(  # noqa: SLF001
                                        dt_util.now(), "off_peak",
                                    )
                                except Exception:  # noqa: BLE001
                                    _live_dt = None
                                if _live_dt is not None:
                                    if _live_dt.tzinfo is None:
                                        _live_dt = _live_dt.replace(
                                            tzinfo=dt_util.UTC,
                                        )
                                    delta = abs(
                                        (parsed_bnd - _live_dt).total_seconds()
                                    )
                                    if delta > 3600:
                                        stale = True
                    # Review B HIGH — TOU-period identity. The boundary
                    # above is recomputed from `now` at SAVE time, so a latch
                    # saved in mid_peak/peak (completed chunk A) carries the
                    # NEXT chunk's boundary; and at boot the TOU engine's
                    # `_last_period` is None, so no off_peak-entry reset
                    # fires. A restart spanning off_peak entry would restore
                    # chunk A's latch onto chunk B → the night's arbitrage
                    # sits in WAIT. Drop it when the boot period is off_peak
                    # and the save was not. Legacy payload (no `period`) →
                    # today's behaviour.
                    if not stale:
                        _saved_period = latch_payload.get("period")
                        _boot_period = _latch_tou_period(battery, dt_util.now())
                        if (
                            _boot_period == "off_peak"
                            and _saved_period is not None
                            and _saved_period != "off_peak"
                        ):
                            stale = True
                    if stale:
                        _LOGGER.info(
                            "Rider: arbitrage chunk latch NOT restored "
                            "(stale/passed boundary=%s completed=%s)",
                            boundary_iso, completed,
                        )
                    elif battery._arbitrage_chunk_completed:  # noqa: SLF001
                        _LOGGER.debug(
                            "Rider: arbitrage chunk latch — fresh live "
                            "value already set; skipping restore clobber",
                        )
                    else:
                        battery._arbitrage_chunk_completed = True  # noqa: SLF001
                        battery._arbitrage_active = True  # noqa: SLF001
                        _LOGGER.info(
                            "Rider: restored arbitrage chunk latch "
                            "(completed=True boundary=%s) — first "
                            "off_peak tick will HOLD at target",
                            boundary_iso,
                        )
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "arbitrage chunk latch restore raised (swallowed)",
                    exc_info=True,
                )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "wv persist restore failed (swallowed)", exc_info=True,
            )

    def _warn_lkg_save_failed_once(self, what: str) -> None:
        """B1: an LKG save failure is a WARNING, logged once per boot
        (was DEBUG, which hid EC-LKG-NEVER-PERSISTED-1). Later failures in
        the same boot stay at DEBUG with the traceback."""
        if not getattr(self, "_lkg_save_warned", False):
            self._lkg_save_warned = True
            _LOGGER.warning(
                "%s save failed; restart recovery will start without it",
                what, exc_info=True,
            )
        else:
            _LOGGER.debug("%s save failed (repeat)", what, exc_info=True)

    async def _save_evse_state(self) -> None:
        """Persist EVSE state to DB for restart recovery.

        v<next> WS1: extends the existing 15-min save cadence (no new timer —
        Bug Class #19/#42) with four additional KV writes:
        - `ev_force_charge_until` — canonical durable force-charge expiry
          (Switch RestoreEntity path remains as fast-path; KV wins on conflict).
          Saved as tz-aware ISO string via `dt_util.now().isoformat()` (Bug
          Class #21 — never naive).
        - `evse_fill_priority_paused` — mirrors the existing grid_cap / drain
          KV pattern.
        - `evse_arbitrage_paused` — for parity with the other guard sets
          (operator decision 4).
        - `evse_proactive_offpeak_holds` — new WS2 intent-state.
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        # SHADOW-IMPORT-AUDIT-1 (Bug Class #34): dt_util is used below at the
        # epoch tz-normalisation (before the later function-local import that
        # used to bind it), and energy.py has NO module-level dt_util — so that
        # earlier use raised UnboundLocalError on the tz-naive branch. Bind it
        # once at the top of the function, before any use.
        from homeassistant.util import dt as dt_util
        # EC-LKG-NEVER-PERSISTED-1 (B1, Bug Class #34 family): every KV blob
        # below is `_json.dumps(...)`, but this function never bound `_json`
        # (the restore side binds its own). The NameError was swallowed per
        # block, so the LKG SOC, solar LKG, wv ledger/records and arbitrage
        # latch rows were NEVER written. Bind it once, before any use.
        import json as _json
        try:
            for evse_id in self._ev._evse:
                await db.save_evse_state(
                    evse_id=evse_id,
                    paused_by_energy=evse_id in self._ev._paused_by_us,
                    excess_solar_active=evse_id in self._ev._excess_solar_active,
                )
            # Phase-2 refactor: list-shape KV writes derived from
            # EV_REGISTRY.iter_persisted_lists() — one loop replaces
            # eight hand-rolled `save_energy_state` calls. Extracted to
            # `_save_registry_owner_lists` (phase-3 C-HIGH-1) so the
            # phase-2b persistence oracle can drive the exact production
            # writer against a KV-capture fake DB.
            await self._save_registry_owner_lists(db)
            # Fix-up D-CRIT-2 (Batch 1) — persist the epoch wall-clock
            # alongside the pause set. Restart mid-outage otherwise resets
            # the epoch to post-restart now(), zeroing the max-defer bound
            # (D-LOW-1). Empty-string sentinel matches the ev_force_charge
            # pattern above; restore side treats "" as "no persisted epoch"
            # and falls back to now() (the pre-fix behavior for that leg).
            epoch = self._ev._blind_window_epoch_started_at
            if epoch is not None:
                if epoch.tzinfo is None:
                    epoch = epoch.replace(tzinfo=dt_util.UTC)
                await db.save_energy_state(
                    "evse_blind_window_epoch_started_at",
                    epoch.isoformat(),
                )
            else:
                await db.save_energy_state(
                    "evse_blind_window_epoch_started_at",
                    "",
                )
            # evse-charge-onset Rev 6 - no anchor persistence (retired).
            # D5 (blind-window guard): persist LKG SOC snapshot (value +
            # timestamp). Consumed by the SOCEnvelope decay math on restart.
            battery = getattr(self, "_battery", None)
            if battery is not None:
                try:
                    snap = battery.get_lkg_snapshot()
                    if snap:
                        await db.save_energy_state(
                            "battery_soc_lkg",
                            _json.dumps(snap),
                        )
                except Exception:  # noqa: BLE001
                    self._warn_lkg_save_failed_once("LKG SOC")
                # EC-DEGRADED-DATA-POLICY-1 D1 stream trust + D4/R2-8 page
                # latches. Event-saved by BatteryStrategy on every trust
                # transition / latch (R2-3), and on this cadence.
                for _key, _fn in (
                    ("battery_soc_stream_trust", "get_stream_trust_snapshot"),
                    ("ec_untrusted_page_latch", "get_page_latch_snapshot"),
                    ("ec_r1_preserve_latch", "get_r1_latch_snapshot"),
                ):
                    try:
                        _get = getattr(battery, _fn, None)
                        _snap = _get() if _get is not None else None
                        if isinstance(_snap, dict):
                            await db.save_energy_state(
                                _key, _json.dumps(_snap),
                            )
                    except Exception:  # noqa: BLE001
                        _LOGGER.debug(
                            "%s save failed (swallowed)", _key, exc_info=True,
                        )
                # LKG wave 1 D2 — piggyback solar LKG persist on the SOC
                # persist cadence (same EC persist call; no new writer).
                try:
                    s_snap = battery.get_solar_lkg_snapshot()
                    if s_snap:
                        await db.save_energy_state(
                            "solar_production_w_lkg",
                            _json.dumps(s_snap),
                        )
                except Exception:  # noqa: BLE001
                    self._warn_lkg_save_failed_once("solar LKG")
            # v<next> WS1 D1.1: force-charge expiry (canonical durable copy).
            # tz-aware ISO; on restore goes through dt_util.parse_datetime.
            fc_until = self._ev._force_charge_until
            if fc_until is not None:
                # Ensure tz-aware (defensive; setter only accepts UTC-aware).
                # dt_util now imported once at the top of this function
                # (SHADOW-IMPORT-AUDIT-1) — the former local import here is what
                # made the earlier epoch use raise UnboundLocalError.
                if fc_until.tzinfo is None:
                    fc_until = fc_until.replace(tzinfo=dt_util.UTC)
                await db.save_energy_state(
                    "ev_force_charge_until",
                    fc_until.isoformat(),
                )
            else:
                # F1 fix-up: when the window auto-expires (energy_pool.py
                # determine_actions ~L450, _is_force_charge_active ~L583),
                # `_force_charge_until` is set back to None. Without this
                # else-branch the stale future-ISO row would linger in
                # `energy_state` and the only thing keeping it from being
                # honored on restore is the `parsed > dt_util.utcnow()`
                # future-check (fragile). Empty-string sentinel contract:
                # the restore side's `if fc_iso:` truthiness guard treats
                # "" as falsy → no override applied. Verified at
                # `_restore_evse_state` `if fc_iso:` above.
                await db.save_energy_state(
                    "ev_force_charge_until",
                    "",
                )
            # Rider (2026-07-13, B-LOW-2 close): persist write-verification
            # RAM state so a restart does not blind the reversion sweep +
            # `last_verified_write_*` attrs until the next command. Reuses
            # this existing 15-min save cadence + teardown hook — no new
            # timer (Bug Class #19/#42). Two KV keys:
            #   `wv_commanded_ledger` — the three `_last_*_command(_at)`
            #      tuples on `energy_battery` (source-of-truth for
            #      supersession + reversion sweep).
            #   `wv_verified_records` — WriteVerifier `_records` per
            #      surface (backs `last_verified_write_*` display attrs).
            # Timestamps go out as tz-aware ISO (Bug Class #21). Restore
            # side PRESERVES them so age renders honestly.
            try:
                battery = getattr(self, "_battery", None)
                if battery is not None:
                    ledger_payload: dict[str, dict[str, Any]] = {}

                    def _iso(x):
                        if x is None:
                            return None
                        try:
                            return x.isoformat()
                        except Exception:  # noqa: BLE001
                            return None

                    ledger_payload["reserve_soc"] = {
                        "commanded": battery._last_reserve_level,  # noqa: SLF001
                        "commanded_at": _iso(battery._last_reserve_level_at),  # noqa: SLF001
                    }
                    ledger_payload["charge_from_grid"] = {
                        "commanded": battery._last_charge_from_grid_command,  # noqa: SLF001
                        "commanded_at": _iso(
                            battery._last_charge_from_grid_command_at,  # noqa: SLF001
                        ),
                        # Review-D L2: per-dispatch stamp for the restore
                        # age gate (newer of the two).
                        "last_on_dispatch_at": _iso(
                            getattr(self, "_last_cfg_on_dispatch_at", None),
                        ),
                    }
                    ledger_payload["storage_mode"] = {
                        "commanded": battery._last_storage_mode_command,  # noqa: SLF001
                        "commanded_at": _iso(
                            battery._last_storage_mode_command_at,  # noqa: SLF001
                        ),
                    }
                    await db.save_energy_state(
                        "wv_commanded_ledger",
                        _json.dumps(ledger_payload),
                    )
                verifier = getattr(self, "_write_verifier", None)
                if verifier is not None:
                    records_payload = verifier.dump_records_for_persist()
                    await db.save_energy_state(
                        "wv_verified_records",
                        _json.dumps(records_payload),
                    )
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "wv persist save failed (swallowed)", exc_info=True,
                )
            # v5.17.1 D2 — persist arbitrage completed-chunk latch + the
            # window identity (boundary_dt) so a restart mid-hold does
            # NOT re-trigger the 2026-07-14 incident (rung_0 closes gate
            # on reboot, drain fallback releases the buffer). Payload:
            #   {"completed": bool, "boundary_iso": "<tz-aware ISO>"}
            # Restore side drops the latch when the persisted boundary
            # has passed (staleness = boundary-identity mismatch), so a
            # `reset_arbitrage_chunk` firing before restore cannot be
            # undone. Follows the existing rider conventions:
            # no new timer, tz-aware ISO (Bug Class #21), 10h age gate
            # via `restore_energy_state_with_age`.
            try:
                from homeassistant.util import dt as dt_util
                battery = getattr(self, "_battery", None)
                if battery is not None:
                    boundary_iso: str | None = None
                    if getattr(battery, "_arbitrage_chunk_completed", False):
                        try:
                            _bnd_dt, _, _mins = battery._attain_target_boundary(  # noqa: SLF001
                                dt_util.now(), "off_peak",
                            )
                            if _bnd_dt is not None:
                                if _bnd_dt.tzinfo is None:
                                    _bnd_dt = _bnd_dt.replace(tzinfo=dt_util.UTC)
                                boundary_iso = _bnd_dt.isoformat()
                        except Exception:  # noqa: BLE001
                            boundary_iso = None
                    latch_payload = {
                        "completed": bool(
                            getattr(battery, "_arbitrage_chunk_completed", False)
                        ),
                        "boundary_iso": boundary_iso,
                        # Review B HIGH: the TOU period at save time, so
                        # restore can tell a pre-off_peak-entry latch.
                        "period": _latch_tou_period(battery, dt_util.now()),
                    }
                    await db.save_energy_state(
                        "arbitrage_chunk_latch",
                        _json.dumps(latch_payload),
                    )
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "arbitrage chunk latch persist save failed (swallowed)",
                    exc_info=True,
                )
            # Session B1 — drain-precedence carrier persist.
            # Mirrors the arbitrage-latch pattern above: single JSON blob
            # under `DP_KV_KEY` in `energy_state`. Restore side is
            # `_restore_evse_state` → `restore_from_blob`, which enforces
            # INV-DP2 must-start-by expiry and the
            # `DP_TRANSITION_MAX_DURATION_H` age gate on the persisted
            # transitioned state. `serialize_for_kv` returns a compact JSON
            # string. Best-effort — swallow to match sibling latches.
            try:
                from .energy_drain_precedence import (
                    DP_KV_KEY as _DP_KV_KEY,
                    serialize_for_kv as _dp_serialize,
                )
                carrier = getattr(self, "_dp_carrier", None)
                if carrier is not None:
                    await db.save_energy_state(
                        _DP_KV_KEY,
                        _dp_serialize(carrier),
                    )
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "drain-precedence carrier persist save failed (swallowed)",
                    exc_info=True,
                )
        except Exception as e:
            _LOGGER.warning("Could not save EVSE state to DB: %s", e)

    async def _fit_temp_regression(self) -> None:
        """Fit temperature regression from historical consumption-temperature pairs.

        Requires 30+ paired data points. Uses simple linear regression:
        consumption = base + coeff * |temp - 72|
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            pairs = await db.get_energy_temp_pairs(min_days=30)
            if len(pairs) < 30:
                return

            # Simple linear regression: y = a + b*x
            # where y = consumption_kwh, x = |temp - 72|
            n = len(pairs)
            xs = [abs(t - 72.0) for _, t in pairs]
            ys = [c for c, _ in pairs]
            sum_x = sum(xs)
            sum_y = sum(ys)
            sum_xy = sum(x * y for x, y in zip(xs, ys))
            sum_x2 = sum(x * x for x in xs)

            denom = n * sum_x2 - sum_x * sum_x
            if abs(denom) < 1e-10:
                return  # Degenerate data

            coeff = (n * sum_xy - sum_x * sum_y) / denom
            base = (sum_y - coeff * sum_x) / n

            self._predictor.set_temp_regression(base, coeff)
        except Exception as e:
            _LOGGER.warning("Could not fit temperature regression: %s", e)

    # =========================================================================
    # v3.15.0: Restart resilience + Envoy offline defense
    # =========================================================================

    async def _restore_consumption_history(self) -> None:
        """Restore per-DOW consumption history from energy_daily on startup."""
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            rows = await db.get_consumption_history(days=60)
            if rows:
                self._predictor.restore_consumption_history(rows)
        except Exception as e:
            _LOGGER.warning("Could not restore consumption history: %s", e)

    async def _restore_power_profiles(self) -> None:
        """Restore room power profiles from DB on startup."""
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            rows = await db.load_power_profiles()
            if rows:
                count = self._power_profiles.restore_from_rows(rows)
                _LOGGER.info("Restored %d power profile rows from DB", count)
        except Exception as e:
            _LOGGER.warning("Could not restore power profiles: %s", e)

    async def _save_power_profiles(self) -> None:
        """Persist power profiles to DB."""
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        if getattr(self, "_power_profiles_save_blocked", False):
            # EC-DB-RESTORE-TIMEOUT-1 B-MED: the boot restore of profiles was
            # skipped; the DELETE+INSERT save would wipe the stored history.
            _LOGGER.debug("Power profile save skipped: not restored yet")
            return
        try:
            profiles = self._power_profiles.get_all_profiles()
            if profiles:
                await db.save_power_profiles(profiles)
        except Exception as e:
            _LOGGER.warning("Could not save power profiles: %s", e)

    async def _restore_midnight_snapshot(self) -> None:
        """Restore midnight snapshots + billing from DB on startup.

        Restores:
        - 6 lifetime sensor snapshots (if snapshot date = today)
        - Daily billing accumulators (via CostTracker.restore_daily)
        - _last_reset_date so daily reset logic works correctly
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            snapshot = await db.restore_midnight_snapshot()
            if snapshot is None:
                return

            from homeassistant.util import dt as dt_util
            snapshot_date = snapshot.get("snapshot_date", "")
            today = dt_util.now().date().isoformat()

            if snapshot_date == today:
                # EC-DB-RESTORE-TIMEOUT-1 review A-MED: do ALL DB reads
                # first, then apply state with no await in between. A
                # timeout/cancel at any read then leaves no partial state
                # (e.g. _last_reset_date=today with an unchecked production
                # baseline, which would suppress the first-tick rollover).
                stored_eid = None
                if snapshot.get("lifetime_production") is not None:
                    try:
                        stored_eid = await db.restore_energy_state(
                            ENERGY_STATE_KEY_PRODUCTION_SNAPSHOT_ENTITY
                        )
                    except Exception:  # noqa: BLE001 — unknown = absent
                        stored_eid = None
                try:
                    pa_raw = await db.restore_energy_state(
                        "peak_avoidance_snapshot"
                    )
                except Exception:  # noqa: BLE001
                    pa_raw = None
                    _LOGGER.debug(
                        "peak_avoidance snapshot read failed", exc_info=True,
                    )
                # Restore lifetime snapshots for today's consumption tracking
                self._lifetime_consumption_snapshot = snapshot.get("lifetime_consumption")
                self._lifetime_production_snapshot = snapshot.get("lifetime_production")
                self._lifetime_net_import_snapshot = snapshot.get("lifetime_net_import")
                self._lifetime_net_export_snapshot = snapshot.get("lifetime_net_export")
                self._lifetime_battery_charged_snapshot = snapshot.get("lifetime_battery_charged")
                self._lifetime_battery_discharged_snapshot = snapshot.get("lifetime_battery_discharged")
                self._last_reset_date = today
                # EC-SOLAR-LIFETIME-COUNTER-FLAP-1: the production snapshot
                # is only a valid baseline if it was read from the entity we
                # read now. Absent/different provenance (e.g. the swap from
                # lifetime_energy_production to production_ct_energy_delivered)
                # → poison it to 0.0 (D5a "never seeded" = invalid baseline):
                # today's solar row is NULL rather than a cross-entity delta.
                # 0.0 is not re-seeded by the per-tick seeding (it only fills
                # None); it is replaced at the next midnight reset, or earlier
                # by the Envoy-reboot recovery re-seed in the consumption
                # crosscheck, which re-seeds all legs together (that day is
                # then a consistent partial day, not a cross-entity delta).
                # _production_snapshot_poisoned also suppresses the legacy
                # consumption fallback for the day (see _maybe_reset_daily).
                if self._lifetime_production_snapshot is not None:
                    if stored_eid != self._entity_lifetime_production:
                        _LOGGER.warning(
                            "Production snapshot provenance %r != current "
                            "entity %r — invalidating today's solar baseline",
                            stored_eid, self._entity_lifetime_production,
                        )
                        self._lifetime_production_snapshot = 0.0
                        self._production_snapshot_poisoned = True
                _LOGGER.info(
                    "Restored midnight snapshots for today (%s)", today
                )

                # Restore daily billing accumulators
                self._billing.restore_daily(snapshot)
                # §D7 + B-L1/B-L2 (REV 4 review fix-up): recompute
                # outage-days on restart (no RestoreEntity). Use the
                # tracked background-task API so the loop keeps a strong
                # reference until completion. Falls back to the fire-
                # and-forget creator if the HA runtime lacks the newer
                # API (test stubs).
                _refresh_coro = self._refresh_outage_days_this_cycle()
                _create_bg = getattr(
                    self.hass, "async_create_background_task", None,
                )
                if _create_bg is not None:
                    _create_bg(_refresh_coro, "ura_ec_refresh_outage_days")
                else:
                    self.hass.async_create_task(_refresh_coro)

                # B-HIGH-1/2 (fix-up): restore peak-avoidance accumulators
                # from the sibling energy_state blob (json). Never fatal.
                try:
                    import json as _json
                    if pa_raw:
                        self._peak_avoidance.restore_snapshot(_json.loads(pa_raw))
                except Exception:  # noqa: BLE001
                    _LOGGER.debug(
                        "peak_avoidance snapshot restore failed",
                        exc_info=True,
                    )
            else:
                _LOGGER.debug(
                    "Midnight snapshot date %s != today %s, snapshots will re-seed",
                    snapshot_date, today,
                )
        except Exception as e:
            _LOGGER.warning("Could not restore midnight snapshot: %s", e)

    async def _save_midnight_snapshot(self) -> None:
        """Save snapshot of lifetime sensors + billing accumulators.

        Called at midnight (via _maybe_reset_daily), every 3rd cycle
        (via _periodic_db_writes), and at teardown.
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            from homeassistant.util import dt as dt_util
            billing = self._billing.get_status()
            await db.save_midnight_snapshot({
                "snapshot_date": dt_util.now().date().isoformat(),
                "lifetime_consumption": self._lifetime_consumption_snapshot,
                "lifetime_production": self._lifetime_production_snapshot,
                "lifetime_net_import": self._lifetime_net_import_snapshot,
                "lifetime_net_export": self._lifetime_net_export_snapshot,
                "lifetime_battery_charged": self._lifetime_battery_charged_snapshot,
                "lifetime_battery_discharged": self._lifetime_battery_discharged_snapshot,
                "import_kwh_today": billing.get("import_kwh_today", 0),
                "export_kwh_today": billing.get("export_kwh_today", 0),
                "import_cost_today": billing.get("import_cost_today", 0),
                "export_credit_today": billing.get("export_credit_today", 0),
                "net_cost_today": billing.get("cost_today", 0),
                # §D5 (REV 4) — persist counter baselines + today's source.
                "counter_import_last": billing.get("counter_import_last"),
                "counter_export_last": billing.get("counter_export_last"),
                "billing_source_today": billing.get("billing_source_today"),
            })
            # EC-SOLAR-LIFETIME-COUNTER-FLAP-1: record which entity the
            # persisted production snapshot was read from (checked on restore).
            try:
                await db.save_energy_state(
                    ENERGY_STATE_KEY_PRODUCTION_SNAPSHOT_ENTITY,
                    self._entity_lifetime_production or "",
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("production snapshot provenance save failed", exc_info=True)

            # B-HIGH-1/2 (fix-up): persist peak-avoidance accumulators
            # alongside the midnight snapshot (same cadence — every 3rd
            # decision cycle + midnight + teardown; NOT per-tick).
            try:
                import json as _json
                await db.save_energy_state(
                    "peak_avoidance_snapshot",
                    _json.dumps(self._peak_avoidance.snapshot_state()),
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "peak_avoidance snapshot save failed", exc_info=True
                )

            # Roll the lifetime deltas into the persisted baseline row
            # ONCE per local-date. The tracker method is idempotent — on
            # the 2nd/3rd call same date it returns None. Total writes to
            # savings_lifetime_baseline: 2/day (peak_avoidance + kwh_avoided).
            await self._rollup_savings_lifetime_deltas()
        except Exception as e:
            _LOGGER.warning("Could not save midnight snapshot: %s", e)

    async def _rollup_savings_lifetime_deltas(self) -> None:
        """Fold in-RAM PA lifetime delta into the baseline row (2 writes/day).

        Called from `_save_midnight_snapshot`. Idempotent: the tracker
        returns None on subsequent same-day calls so this method's DB
        writes are capped at 2/day (usd + kwh). Respects the v5.2.1
        write-flood lesson: NEVER call this on the per-tick decision cycle.
        """
        db = self.hass.data.get(_DOMAIN, {}).get("database")
        if db is None:
            return
        try:
            from homeassistant.util import dt as _dtu
            today = _dtu.now().date().isoformat()
            rolled = self._peak_avoidance.pop_lifetime_delta_for_rollup(today)
            if rolled is None:
                return
            usd_delta, kwh_delta = rolled

            # Peak-avoidance $ baseline
            pa_base = self._savings_baselines.get("peak_avoidance") or {}
            new_pa_usd = float(pa_base.get("baseline_usd", 0.0)) + usd_delta
            new_pa_kwh = float(pa_base.get("baseline_kwh", 0.0))
            await db.update_savings_baseline(
                "peak_avoidance", new_pa_usd, new_pa_kwh,
            )
            self._savings_baselines["peak_avoidance"] = {
                **pa_base,
                "baseline_usd": new_pa_usd,
                "baseline_kwh": new_pa_kwh,
            }

            # kWh-avoided baseline (kWh only; usd stays 0)
            kwh_base = self._savings_baselines.get("kwh_avoided") or {}
            new_kwh = float(kwh_base.get("baseline_kwh", 0.0)) + kwh_delta
            await db.update_savings_baseline(
                "kwh_avoided", 0.0, new_kwh,
            )
            self._savings_baselines["kwh_avoided"] = {
                **kwh_base,
                "baseline_usd": 0.0,
                "baseline_kwh": new_kwh,
            }
            _LOGGER.info(
                "Rolled peak-avoidance lifetime delta into baseline: "
                "+$%.4f, +%.4f kWh (date=%s)",
                usd_delta, kwh_delta, today,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "rollup_savings_lifetime_deltas failed", exc_info=True
            )

    async def _save_envoy_cache(self) -> None:
        """Cache current Envoy sensor values to DB (each decision cycle).

        Used on restart to provide last-known values when Envoy is offline.
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return

        # Only cache if Envoy is currently available
        soc = self._battery.battery_soc
        if soc is None:
            return  # Envoy offline — don't overwrite good cache with None
        # ENVOY-PRODUCTION-STALE-1 D4-F (clean-core fix-up 3, B-MED-2):
        # gate the whole write on `_soc_source_last == "envoy"`. If SOC
        # came from LKG or cloud fallback, seeding a next boot with that
        # value would drift the restart cache. And DROP the three ungated
        # instantaneous columns (`net_power`, `solar_production`,
        # `battery_power`) from the payload — they read bare props that
        # could be freshly frozen even when SOC is healthy Envoy. Lifetime
        # counters remain (integrator-shaped — a one-cycle stale read
        # barely moves them). `database.save_envoy_cache` uses `.get()`
        # so missing keys → NULL columns; no schema change.
        if getattr(self._battery, "_soc_source_last", None) != "envoy":
            return

        try:
            await db.save_envoy_cache({
                "soc": soc,
                "battery_capacity": self._predictor._get_battery_capacity_kwh(),
                "lifetime_net_import": self._get_lifetime_net_import(),
                "lifetime_net_export": self._get_lifetime_net_export(),
                "lifetime_production": self._get_lifetime_production(),
                "lifetime_consumption": self._get_lifetime_consumption(),
                "lifetime_battery_charged": self._get_lifetime_battery_charged(),
                "lifetime_battery_discharged": self._get_lifetime_battery_discharged(),
            })
        except Exception as e:
            _LOGGER.warning("Could not save envoy cache: %s", e)

    async def _restore_envoy_cache(self) -> None:
        """Restore last-known Envoy values from DB on startup.

        Used to populate battery_full_time hold cache and provide fallback
        values when Envoy is slow to come online after HA restart.
        Skips if cache is older than 4 hours (stale after extended downtime).
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            cache = await db.restore_envoy_cache()
            if cache is None:
                return

            # Staleness check: skip if cache is older than 4 hours
            from homeassistant.util import dt as dt_util
            updated_at = cache.get("updated_at")
            if updated_at:
                try:
                    cache_time = dt_util.parse_datetime(updated_at)
                    if cache_time is not None:
                        age_hours = (dt_util.utcnow() - cache_time).total_seconds() / 3600
                        if age_hours > 4:
                            _LOGGER.info(
                                "Envoy cache is %.1f hours old, skipping restore",
                                age_hours,
                            )
                            return
                except (ValueError, TypeError):
                    pass

            # Restore battery_full_time hold cache from cached SOC
            cached_soc = cache.get("soc")
            if cached_soc is not None and cached_soc >= 99:
                self._last_battery_full_time = "already_full"

            _LOGGER.info(
                "Restored envoy cache: SOC=%.0f%%, net_power=%.1f kW",
                cached_soc or 0, cache.get("net_power") or 0,
            )
        except Exception as e:
            _LOGGER.warning("Could not restore envoy cache: %s", e)

    async def _restore_load_shedding_level(self) -> None:
        """Restore load shedding active level + bundle from DB on startup.

        load-shedding-correctness D2:
          * Prefers atomic `load_shedding_bundle` JSON (level + pre-shed
            pool speed + EV pause set + plug pause set) and re-populates
            in-memory ownership state.
          * Falls back to the legacy integer-only `load_shedding_level`
            key for back-compat.
          * Does NOT re-issue `switch.turn_off` / `number.set_value`
            actions: LIVE STATE IS AUTHORITY post-restart (mirrors
            v5.3.7/v5.3.9 reboot recovery). The next escalation tick
            catches up if reality drifted.

        Sets a grace period to prevent immediate de-escalation before
        sustained readings buffer refills.
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        import json
        bundle_str: str | None = None
        try:
            bundle_str = await db.restore_energy_state("load_shedding_bundle")
        except Exception as e:  # noqa: BLE001 — defensive
            _LOGGER.debug("Could not restore load shedding bundle: %s", e)
            bundle_str = None

        restored_from_bundle = False
        if bundle_str:
            try:
                bundle = json.loads(bundle_str)
            except (ValueError, TypeError) as e:
                _LOGGER.warning(
                    "Load shedding bundle parse failed (%s) — "
                    "falling back to legacy integer restore",
                    e,
                )
                bundle = None
            if isinstance(bundle, dict):
                try:
                    level = int(bundle.get("level", 0))
                    self._load_shedding_active_level = level
                    pool_orig = bundle.get("pool_original_speed")
                    if pool_orig is not None:
                        try:
                            self._pool._original_speed = float(pool_orig)
                            # B-CRIT-2 fix-up: the pool's OTHER owner
                            # (TOU PoolOptimizer.determine_actions) gates
                            # restore on ``_state != POOL_STATE_NORMAL``.
                            # Without setting REDUCED on restore the pool
                            # is orphaned at POOL_REDUCED_SPEED until a
                            # fresh in-peak de-escalation happens to fire.
                            from .energy_pool import POOL_STATE_REDUCED
                            self._pool._state = POOL_STATE_REDUCED
                        except (ValueError, TypeError):
                            self._pool._original_speed = None
                    ev_set = bundle.get("ev_set") or []
                    plug_set = bundle.get("plug_set") or []
                    if isinstance(ev_set, list):
                        self._ev._paused_by_load_shed = {
                            str(x) for x in ev_set
                        }
                    if isinstance(plug_set, list):
                        self._smart_plugs._paused_by_load_shed = {
                            str(x) for x in plug_set
                        }
                    # C-HIGH-1 fix-up: rehydrate per-device "was on at
                    # shed-time" so post-restart release honors manual-OFF.
                    ev_was_on = bundle.get("ev_was_on_at_shed") or {}
                    plug_was_on = bundle.get("plug_was_on_at_shed") or {}
                    if isinstance(ev_was_on, dict):
                        self._ev._load_shed_was_on_at_shed = {
                            str(k): bool(v) for k, v in ev_was_on.items()
                        }
                    if isinstance(plug_was_on, dict):
                        self._smart_plugs._load_shed_was_on_at_shed = {
                            str(k): bool(v) for k, v in plug_was_on.items()
                        }
                    if level > 0:
                        self._load_shedding_grace_cycles = 3
                        self._last_release_reason = "restart_restored"
                        _LOGGER.info(
                            "Restored load shedding bundle: level=%d "
                            "ev=%d plugs=%d pool_orig=%s",
                            level,
                            len(self._ev._paused_by_load_shed),
                            len(self._smart_plugs._paused_by_load_shed),
                            self._pool._original_speed,
                        )
                    restored_from_bundle = True
                except (ValueError, TypeError) as e:
                    _LOGGER.warning(
                        "Load shedding bundle field invalid (%s) — "
                        "falling back to legacy restore",
                        e,
                    )

        if not restored_from_bundle:
            # Legacy integer-only restore (older deploy).
            try:
                level_str = await db.restore_energy_state("load_shedding_level")
                if level_str is not None:
                    self._load_shedding_active_level = int(level_str)
                    if self._load_shedding_active_level > 0:
                        self._load_shedding_grace_cycles = 3
                        _LOGGER.info(
                            "Restored load shedding level (legacy): %d "
                            "(grace period: %d cycles)",
                            self._load_shedding_active_level,
                            self._load_shedding_grace_cycles,
                        )
            except (ValueError, TypeError):
                pass
            except Exception as e:  # noqa: BLE001
                _LOGGER.warning("Could not restore load shedding level: %s", e)

    async def _save_load_shedding_level(self) -> None:
        """Persist load shedding state to DB.

        load-shedding-correctness D2: writes a SINGLE atomic JSON bundle
        (`load_shedding_bundle`) — one KV row covers level + pool pre-
        shed speed + EV/plug pause sets. The atomic bundle (rather than
        split keys) mirrors the v5.2.2 batched-write lesson: one write
        per cycle, not N. Keeps the legacy `load_shedding_level` key for
        a back-out window.
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        import json
        bundle = {
            "level": int(self._load_shedding_active_level),
            "pool_original_speed": (
                float(self._pool._original_speed)
                if self._pool._original_speed is not None
                else None
            ),
            "ev_set": sorted(self._ev._paused_by_load_shed),
            "plug_set": sorted(self._smart_plugs._paused_by_load_shed),
            # C-HIGH-1 fix-up: persist per-device live-state-at-shed so
            # restart-then-release honors manual-OFF (the device was off
            # when claimed → it stays off on release).
            "ev_was_on_at_shed": dict(self._ev._load_shed_was_on_at_shed),
            "plug_was_on_at_shed": dict(
                self._smart_plugs._load_shed_was_on_at_shed
            ),
        }
        try:
            bundle_str = json.dumps(bundle, sort_keys=True)
        except (TypeError, ValueError) as e:
            _LOGGER.warning("Could not serialize load shedding bundle: %s", e)
            return
        # A/B-HIGH-3 fix-up: throttle on-change for periodic-write callers.
        # If the bundle bytes match the last persisted bundle, skip the DB
        # round-trip (cheap, but mirrors the v5.2.2 write-flood lesson —
        # don't spin the queue unnecessarily).
        if bundle_str == getattr(self, "_last_load_shed_bundle_str", None):
            return
        try:
            await db.save_energy_state("load_shedding_bundle", bundle_str)
            # Legacy back-out key — one cycle of dual-write.
            await db.save_energy_state(
                "load_shedding_level", str(self._load_shedding_active_level)
            )
            self._last_load_shed_bundle_str = bundle_str
        except Exception as e:  # noqa: BLE001
            _LOGGER.warning("Could not save load shedding bundle: %s", e)

    def _get_lifetime_consumption(self) -> float | None:
        """Read Envoy lifetime energy consumption (MWh, monotonically increasing)."""
        return self._get_state_float(self._entity_lifetime_consumption)

    def _get_lifetime_production(self) -> float | None:
        """Read Envoy lifetime energy production (MWh, monotonically increasing)."""
        return self._get_state_float(self._entity_lifetime_production)

    def _get_lifetime_net_import(self) -> float | None:
        """Read Envoy lifetime net energy consumption/import (MWh, monotonically increasing)."""
        return self._get_state_float(self._entity_lifetime_net_import)

    def _get_lifetime_net_export(self) -> float | None:
        """Read Envoy lifetime net energy production/export (MWh, monotonically increasing)."""
        return self._get_state_float(self._entity_lifetime_net_export)

    def _get_lifetime_battery_discharged(self) -> float | None:
        """Read Envoy lifetime battery energy discharged (MWh, monotonically increasing)."""
        return self._get_state_float(self._entity_lifetime_battery_discharged)

    def _get_lifetime_battery_charged(self) -> float | None:
        """Read Envoy lifetime battery energy charged (MWh, monotonically increasing)."""
        return self._get_state_float(self._entity_lifetime_battery_charged)

    @staticmethod
    def _is_valid_lifetime_baseline(
        snap: float | None, current: float | None
    ) -> bool:
        """PLANNING_ec_billing_emporia_counters §D5a — baseline-validity.

        A valid baseline for a lifetime-delta computation requires: snap
        and current both known, snap strictly > 0 (zero means the entity
        was unavailable at midnight and never seeded), and current >= snap
        (monotonic — a negative delta is an Envoy reboot). On failure the
        caller MUST write consumption_kwh = NULL rather than ×1000-ing a
        kWh-vs-kWh-baseline that is actually MWh-vs-zero (the 4 bad rows
        2026-06-19 / 08-20 / 08-28 / 08-30). DO NOT remove ×1000 at the
        call sites: units are MWh (uom verified live 2026-10-09).
        """
        return (
            snap is not None and current is not None
            and snap > 0.0 and current >= snap
        )

    def _production_not_flapped(
        self, snap: float | None, current: float | None
    ) -> bool:
        """EC-SOLAR-LIFETIME-COUNTER-FLAP-1 — reject a flapped counter.

        A lifetime counter that briefly reads ~0.046 MWh while its true value
        is ~20 MWh passes _is_valid_lifetime_baseline when BOTH ends of the day
        caught the flap (delta 0.0 → silent zero solar), and a snapshot caught
        mid-flap against a healthy current yields a ~20 MWh "day". Reject a
        snapshot below (1 - LIFETIME_PRODUCTION_MAX_DROP_FRACTION) x the
        in-memory high-water mark. A flapped CURRENT needs no separate check:
        either snap > current (non-monotonic, already rejected) or
        snap <= current < floor (snap rejected here). No mark yet → passes.
        """
        hwm = self._lifetime_production_hwm
        if hwm is None or snap is None or current is None:
            return True
        return snap >= hwm * (1.0 - LIFETIME_PRODUCTION_MAX_DROP_FRACTION)

    def _maybe_reset_daily(self) -> None:
        """Reset daily counters and feed accuracy tracking if date changed.

        v3.14.0: Derives true daily consumption from 5 independent lifetime sensors:
        actual = grid_import + (solar_produced - solar_exported) + (battery_discharged - battery_charged)
        The (solar_produced - solar_exported) term includes solar that charged the battery,
        so we must subtract battery_charged to avoid double-counting.
        On this Envoy lifetime_energy_consumption is TOTAL home consumption (measured
        2026-09-23; the net figure is lifetime_net_energy_consumption). The derived
        formula is accurate regardless of CT mode.
        Must run BEFORE billing.accumulate() to capture yesterday's totals.
        """
        from homeassistant.util import dt as dt_util
        today = dt_util.now().date().isoformat()

        # Read all 6 lifetime values for snapshot tracking
        current_lifetime = self._get_lifetime_consumption()
        current_production = self._get_lifetime_production()
        current_net_import = self._get_lifetime_net_import()
        current_net_export = self._get_lifetime_net_export()
        current_battery_charged = self._get_lifetime_battery_charged()
        current_battery_discharged = self._get_lifetime_battery_discharged()
        # EC-SOLAR-LIFETIME-COUNTER-FLAP-1: the mark only ever rises, so a
        # flapped-low reading cannot drag it down.
        if current_production is not None and (
            self._lifetime_production_hwm is None
            or current_production > self._lifetime_production_hwm
        ):
            self._lifetime_production_hwm = current_production
        # Known limit: a GENUINE counter reset (Envoy/CT replaced, counter
        # restarts near 0) is indistinguishable from a flap, so days are
        # rejected (NULL) until the next HA restart clears this in-memory mark.

        if today != self._last_reset_date:
            # Capture yesterday's billing totals BEFORE they're reset
            yesterday_totals = self._billing.get_yesterday_totals()

            # Calculate yesterday's actual consumption from lifetime deltas
            actual_kwh = None
            solar_produced_kwh = None

            # §D5a (REV 4): fail-closed on ANY of the 5 legs' baseline
            # being invalid (None, zero, or non-monotonic). Writes NULL
            # rather than silently multiplying MWh×1000 against a zero
            # snapshot — the mechanism that produced the 4 bad rows.
            # EC-SOLAR-LIFETIME-COUNTER-FLAP-1: production baseline rejected
            # by the provenance poison or the flap guard. On such a day the
            # legacy net-import-only fallback is a known-wrong consumption
            # figure, so it must not be written or learned from.
            _production_rejected = self._production_snapshot_poisoned or not self._production_not_flapped(
                self._lifetime_production_snapshot, current_production
            )
            _d5a_derived_ok = (
                self._last_reset_date
                and self._is_valid_lifetime_baseline(
                    self._lifetime_production_snapshot, current_production
                )
                and self._production_not_flapped(
                    self._lifetime_production_snapshot, current_production
                )
                and self._is_valid_lifetime_baseline(
                    self._lifetime_net_import_snapshot, current_net_import
                )
                and self._is_valid_lifetime_baseline(
                    self._lifetime_net_export_snapshot, current_net_export
                )
                and self._is_valid_lifetime_baseline(
                    self._lifetime_battery_charged_snapshot,
                    current_battery_charged,
                )
                and self._is_valid_lifetime_baseline(
                    self._lifetime_battery_discharged_snapshot,
                    current_battery_discharged,
                )
            )

            # v3.14.0: Primary path — derive from 5 independent lifetime sensors
            if _d5a_derived_ok:
                # Lifetime values are in MWh — convert deltas to kWh
                grid_import_kwh = (current_net_import - self._lifetime_net_import_snapshot) * 1000.0
                solar_produced_kwh = (current_production - self._lifetime_production_snapshot) * 1000.0
                solar_exported_kwh = (current_net_export - self._lifetime_net_export_snapshot) * 1000.0
                battery_charged_kwh = (current_battery_charged - self._lifetime_battery_charged_snapshot) * 1000.0
                battery_discharged_kwh = (current_battery_discharged - self._lifetime_battery_discharged_snapshot) * 1000.0

                # Guard: negative delta means Envoy reboot mid-day — skip derived path
                if (
                    grid_import_kwh < 0 or solar_produced_kwh < 0
                    or solar_exported_kwh < 0 or battery_charged_kwh < 0
                    or battery_discharged_kwh < 0
                ):
                    _LOGGER.warning(
                        "Negative lifetime delta detected (possible Envoy reboot), "
                        "skipping derived consumption"
                    )
                    actual_kwh = None
                    solar_produced_kwh = None
                else:
                    # solar_self_consumed includes solar→battery, so subtract battery_charged
                    # to avoid double-counting: consumption = grid + solar_self - battery_charged + battery_discharged
                    solar_self_consumed = solar_produced_kwh - solar_exported_kwh
                    net_battery_kwh = battery_discharged_kwh - battery_charged_kwh
                    actual_kwh = grid_import_kwh + solar_self_consumed + net_battery_kwh
                    _LOGGER.info(
                        "Derived consumption: grid=%.1f + solar_self=%.1f + net_battery=%.1f = %.1f kWh",
                        grid_import_kwh, solar_self_consumed, net_battery_kwh, actual_kwh,
                    )
            # Fallback: legacy delta (net grid import only, known inaccurate with net-consumption CT)
            # §D5a: baseline-validity guard — fail-closed if the lifetime
            # consumption snapshot is zero/None. Without this guard a
            # restart leaving snap=0 produced MWh×1000 kWh garbage rows.
            elif _production_rejected:
                _LOGGER.warning(
                    "Production baseline rejected (provenance swap or counter "
                    "flap: snap=%s current=%s hwm=%s) — consumption NULL, no "
                    "legacy fallback, no forecast learning today",
                    self._lifetime_production_snapshot, current_production,
                    self._lifetime_production_hwm,
                )
            elif (
                self._last_reset_date
                and self._is_valid_lifetime_baseline(
                    self._lifetime_consumption_snapshot, current_lifetime
                )
            ):
                delta_mwh = current_lifetime - self._lifetime_consumption_snapshot
                actual_kwh = delta_mwh * 1000.0
                _LOGGER.warning(
                    "Using legacy consumption delta (net import only) = %.1f kWh — "
                    "derived sensors not yet available",
                    actual_kwh,
                )
            else:
                _LOGGER.info(
                    "D5a: skipping legacy consumption derivation — invalid baseline "
                    "(snap=%s current=%s)",
                    self._lifetime_consumption_snapshot, current_lifetime,
                )

            # Guard: reject negative or zero actual consumption (e.g., partial Envoy reboot)
            if actual_kwh is not None and actual_kwh <= 0:
                _LOGGER.warning(
                    "Computed consumption %.1f kWh is non-positive, discarding", actual_kwh
                )
                actual_kwh = None
                solar_produced_kwh = None

            accuracy_result = None
            predicted_consumption = None

            # R1 (2026-07-16): stash source marker for the DAO write below.
            predicted_source: str | None = None

            if actual_kwh is not None:
                self._predictor.record_actual_consumption(actual_kwh)

                # Evaluate yesterday's forecast accuracy
                forecast = self._predictor._get_current_prediction()
                predicted_consumption = forecast.get("predicted_consumption_kwh")
                predicted_source = forecast.get("predicted_consumption_source")
                accuracy_result = self._accuracy.evaluate_accuracy(
                    predicted_consumption, actual_kwh, self._last_reset_date
                )
                if accuracy_result:
                    _LOGGER.info(
                        "Forecast accuracy: predicted=%.1f actual=%.1f error=%.1f kWh (%.1f%%)",
                        predicted_consumption or 0,
                        actual_kwh,
                        accuracy_result["error_kwh"],
                        accuracy_result["pct_error"],
                    )

                # Feed Bayesian adjustment back to predictor
                self._predictor._adjustment_factor = self._accuracy.get_adjustment_factor()

                # v3.13.3: Feed solar forecast error baseline
                if accuracy_result:
                    self._solar_forecast_error_baseline.update(
                        abs(accuracy_result["pct_error"])
                    )

            # v3.13.3: Feed daily import cost baseline
            if yesterday_totals:
                import_cost = yesterday_totals.get("import_cost", 0)
                if import_cost > 0:
                    self._daily_import_cost_baseline.update(import_cost)

            # Save daily snapshot to DB (async fire-and-forget)
            if yesterday_totals:
                error_pct = accuracy_result["pct_error"] if accuracy_result else None
                adj_factor = self._accuracy.get_adjustment_factor() if accuracy_result else None
                avg_temp = self._predictor._prediction_temperature
                self.hass.async_create_task(
                    self._save_daily_snapshot(
                        yesterday_totals,
                        actual_kwh,
                        solar_production_kwh=solar_produced_kwh,
                        predicted_consumption_kwh=predicted_consumption,
                        prediction_error_pct=error_pct,
                        adjustment_factor=adj_factor,
                        avg_temperature=avg_temp,
                        predicted_consumption_source=predicted_source,
                    )
                )

            # v3.11.0: Daily DB cleanup
            self.hass.async_create_task(self._daily_db_cleanup())

            # Reset ALL 6 snapshots for new day
            self._lifetime_consumption_snapshot = current_lifetime
            self._lifetime_production_snapshot = current_production
            self._production_snapshot_poisoned = False
            self._lifetime_net_import_snapshot = current_net_import
            self._lifetime_net_export_snapshot = current_net_export
            self._lifetime_battery_charged_snapshot = current_battery_charged
            self._lifetime_battery_discharged_snapshot = current_battery_discharged
            self._tou_transition_count = 0
            self._last_reset_date = today

            # v3.15.0: Persist new day's midnight snapshot immediately
            self.hass.async_create_task(self._save_midnight_snapshot())
        else:
            # Seed each snapshot independently as entities become available
            if self._lifetime_consumption_snapshot is None and current_lifetime is not None:
                self._lifetime_consumption_snapshot = current_lifetime
            if self._lifetime_production_snapshot is None and current_production is not None:
                self._lifetime_production_snapshot = current_production
            if self._lifetime_net_import_snapshot is None and current_net_import is not None:
                self._lifetime_net_import_snapshot = current_net_import
            if self._lifetime_net_export_snapshot is None and current_net_export is not None:
                self._lifetime_net_export_snapshot = current_net_export
            if self._lifetime_battery_charged_snapshot is None and current_battery_charged is not None:
                self._lifetime_battery_charged_snapshot = current_battery_charged
            if self._lifetime_battery_discharged_snapshot is None and current_battery_discharged is not None:
                self._lifetime_battery_discharged_snapshot = current_battery_discharged

    async def _refresh_outage_days_this_cycle(self) -> None:
        """Recompute `_outage_days_this_cycle` on the CostTracker.

        §D7 single producer (REV 4 op req 2026-10-09). Called at setup
        and after each daily rollover; no new timer. On restart the
        value is RE-COMPUTED from the DB (not RestoreEntity-restored).
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            from homeassistant.util import dt as _dt
            cycle_start = self._billing._get_cycle_start(_dt.now())
            next_month = cycle_start.month + 1
            next_year = cycle_start.year
            if next_month > 12:
                next_month = 1
                next_year += 1
            try:
                cycle_end = cycle_start.replace(
                    year=next_year, month=next_month
                )
            except ValueError:
                from datetime import timedelta as _td
                cycle_end = cycle_start + _td(days=30)
            count = await db.count_outage_days_in_cycle(
                cycle_start.isoformat(), cycle_end.isoformat()
            )
            self._billing._outage_days_this_cycle = int(count)
        except Exception as e:  # noqa: BLE001
            _LOGGER.debug("outage-days refresh failed: %s", e)

    async def _save_daily_snapshot(
        self,
        totals: dict,
        consumption_kwh: float | None,
        solar_production_kwh: float | None = None,
        predicted_consumption_kwh: float | None = None,
        prediction_error_pct: float | None = None,
        adjustment_factor: float | None = None,
        avg_temperature: float | None = None,
        predicted_consumption_source: str | None = None,
    ) -> None:
        """Save yesterday's billing totals to energy_daily table."""
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            # §D6b: prefer the per-day flag computed at rollover (reflects
            # the day being closed, incl. counter_gap when staleness
            # exceeded COUNTER_OUTAGE_FALLBACK_HRS). Falls back to the
            # live `billing_source_today` if the totals dict omits it
            # (older callers / tests).
            billing_src = totals.get("billing_source") if isinstance(totals, dict) else None
            if not billing_src:
                try:
                    billing_src = self._billing.get_status().get(
                        "billing_source_today"
                    )
                except Exception:  # noqa: BLE001
                    pass
            await db.log_energy_daily(
                date_str=totals["date"],
                import_kwh=totals["import_kwh"],
                export_kwh=totals["export_kwh"],
                import_cost=totals["import_cost"],
                export_credit=totals["export_credit"],
                net_cost=totals["net_cost"],
                consumption_kwh=consumption_kwh,
                solar_production_kwh=solar_production_kwh,
                predicted_consumption_kwh=predicted_consumption_kwh,
                avg_temperature=avg_temperature,
                prediction_error_pct=prediction_error_pct,
                adjustment_factor=adjustment_factor,
                predicted_consumption_source=predicted_consumption_source,
                billing_source=billing_src,
            )
            _LOGGER.info(
                "Saved daily energy snapshot for %s: import=%.1f export=%.1f cost=$%.2f",
                totals["date"], totals["import_kwh"], totals["export_kwh"],
                totals["net_cost"],
            )
            # §D7: recompute outage-days after each rollover.
            await self._refresh_outage_days_this_cycle()
        except Exception as e:
            _LOGGER.error("Failed to save daily energy snapshot: %s", e)

    def _track_envoy_availability(self, decision: dict[str, Any]) -> None:
        """Track Envoy availability and alert on extended outages."""
        from homeassistant.util import dt as dt_util

        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 D1: no Envoy / battery configured → there
            # is nothing to be offline; skip tracking (no "Envoy Offline").
            return
        envoy_ok = decision.get("envoy_available", True)
        if envoy_ok:
            if self._envoy_unavailable_count > 0:
                _LOGGER.info(
                    "Envoy reconnected after %d unavailable cycles",
                    self._envoy_unavailable_count,
                )
            self._envoy_unavailable_count = 0
            self._envoy_last_available = dt_util.now().isoformat()
            # D7: clear degraded flag on recovery.
            self._envoy_degraded = False
            self._envoy_degraded_since = None
        else:
            self._envoy_unavailable_count += 1
            # D7: mark degraded; stamp `_since` on first unavailable cycle.
            if not self._envoy_degraded:
                self._envoy_degraded = True
                self._envoy_degraded_since = dt_util.now().isoformat()
            # Alert via NM after 3 consecutive misses (~15 minutes)
            if self._envoy_unavailable_count == 3:
                self.hass.async_create_task(
                    self._send_nm_alert(
                        title="Envoy Offline",
                        message=(
                            f"Envoy has been unavailable for "
                            f"{self._envoy_unavailable_count * self._decision_interval} minutes. "
                            + self._envoy_offline_tier_text()
                        ),
                        severity="high",
                        hazard_type="envoy_offline",
                        location="main_panel",
                    )
                )

    def _envoy_offline_tier_text(self) -> str:
        """B4 (resilience A6): say what the strategy is actually using.
        The old fixed text ("holding — no commands being issued") was
        false on cloud / stream / LKG ticks. Reads THIS tick's tier."""
        tier = getattr(getattr(self, "_battery", None), "_tick_soc_source", None)
        if tier == "stream":
            return "Battery strategy is using the local stream battery reading."
        if tier == "lkg":
            return "Battery strategy is using the last good battery reading."
        if tier == "cloud_fallback":
            return (
                "Battery strategy is using the cloud battery reading only; "
                "grid charging is withheld."
            )
        return "Battery strategy is holding: no battery reading."

    def _crosscheck_consumption(self) -> None:
        """Cross-check our lifetime consumption delta against Envoy's energy_consumption_today.

        Runs once per hour. Both sides measure net grid import (with net-consumption CT),
        so divergence indicates Envoy reboot or stale snapshot rather than CT mode issues.
        The actual consumption calculation uses the derived formula in _maybe_reset_daily().
        """
        from homeassistant.util import dt as dt_util
        now = dt_util.now()

        # Only check once per hour to avoid log noise
        if now.hour == self._last_crosscheck_hour:
            return

        # Need both data sources
        current_lifetime = self._get_lifetime_consumption()
        if current_lifetime is None or self._lifetime_consumption_snapshot is None:
            return
        # §D5a: skip the divergence log when the baseline is invalid —
        # otherwise a snap=0 restart produces a bogus "divergence" of
        # (current MWh × 1000) kWh vs Envoy's real today kWh.
        if not self._is_valid_lifetime_baseline(
            self._lifetime_consumption_snapshot, current_lifetime
        ):
            return

        # v4.3.1: None-safe — _entity_consumption_today is None when EC was
        # instantiated without an envoy entity (validation gate would normally
        # block this; defensive guard).
        if self._entity_consumption_today is None:
            return
        envoy_today_state = self.hass.states.get(self._entity_consumption_today)
        if envoy_today_state is None or envoy_today_state.state in ("unknown", "unavailable"):
            return

        try:
            envoy_today_kwh = float(envoy_today_state.state)
        except (ValueError, TypeError):
            return

        # Our delta (MWh → kWh)
        our_delta_kwh = (current_lifetime - self._lifetime_consumption_snapshot) * 1000.0

        self._last_crosscheck_hour = now.hour

        # ENVOY-FLAKINESS-181243-1: some Envoy firmware reports the LIFETIME
        # counter on the "today" sensor (34,412 kWh "today" vs 34.41 MWh
        # lifetime). A day's total can never approach the lifetime total, so
        # that input is unusable: skip the comparison and clear any flag it
        # raised instead of reporting the Envoy as stale.
        if envoy_today_kwh >= current_lifetime * 1000.0 * ENVOY_TODAY_LIFETIME_RATIO_MAX:
            _LOGGER.debug(
                "Consumption cross-check skipped: Envoy today=%.2f kWh is "
                "lifetime-scale (lifetime %.3f MWh); input unusable.",
                envoy_today_kwh,
                current_lifetime,
            )
            self._envoy_data_anomaly_at = None
            return

        # Skip early morning when both values are near zero
        if envoy_today_kwh < 1.0 and our_delta_kwh < 1.0:
            return

        # Check divergence
        reference = max(envoy_today_kwh, our_delta_kwh, 0.1)
        divergence_pct = abs(envoy_today_kwh - our_delta_kwh) / reference * 100

        if divergence_pct > 15:
            _LOGGER.warning(
                "Consumption cross-check divergence: Envoy today=%.2f kWh, "
                "our lifetime delta=%.2f kWh (%.1f%% off). "
                "Possible Envoy reboot or stale snapshot.",
                envoy_today_kwh,
                our_delta_kwh,
                divergence_pct,
            )
            # v4.3.0 D6: surface the anomaly to EnvoyStatusSensor so it can
            # flip from "online" to "stale" even when state objects are fresh.
            self._envoy_data_anomaly_at = dt_util.now().isoformat()
            # v4.6.1 canary: also persist to unified anomaly_log via AnomalyEvent.
            # Parallel write — existing in-memory flag and sensor derivation unchanged.
            self.hass.async_create_task(
                self._store_crosscheck_anomaly_event(
                    envoy_today_kwh=envoy_today_kwh,
                    our_delta_kwh=our_delta_kwh,
                    divergence_pct=divergence_pct,
                )
            )
        elif divergence_pct < 5 and self._envoy_data_anomaly_at is not None:
            # v4.3.0 Review M15 fix: clear anomaly on recovery so the sensor
            # reflects current reality, not a stale 1-hour stale window.
            _LOGGER.info(
                "Consumption cross-check recovered (divergence %.1f%% < 5%%); "
                "clearing envoy data anomaly flag.",
                divergence_pct,
            )
            self._envoy_data_anomaly_at = None

            # If Envoy's daily value is significantly higher, our snapshot may
            # be stale (Envoy rebooted and lifetime reset). Re-seed all snapshots.
            if envoy_today_kwh > our_delta_kwh * 2 and our_delta_kwh < 5:
                _LOGGER.warning(
                    "Re-seeding all lifetime snapshots — likely Envoy reboot detected"
                )
                self._lifetime_consumption_snapshot = current_lifetime
                # v3.14.0: Also re-seed derived formula snapshots
                cp = self._get_lifetime_production()
                if cp is not None:
                    self._lifetime_production_snapshot = cp
                    self._production_snapshot_poisoned = False
                cni = self._get_lifetime_net_import()
                if cni is not None:
                    self._lifetime_net_import_snapshot = cni
                cne = self._get_lifetime_net_export()
                if cne is not None:
                    self._lifetime_net_export_snapshot = cne
                cbc = self._get_lifetime_battery_charged()
                if cbc is not None:
                    self._lifetime_battery_charged_snapshot = cbc
                cbd = self._get_lifetime_battery_discharged()
                if cbd is not None:
                    self._lifetime_battery_discharged_snapshot = cbd

    async def _store_crosscheck_anomaly_event(
        self,
        envoy_today_kwh: float,
        our_delta_kwh: float,
        divergence_pct: float,
    ) -> None:
        """Persist energy cross-check divergence as a unified AnomalyEvent.

        v4.6.1 canary migration: parallel write alongside the existing
        in-memory _envoy_data_anomaly_at flag. The sensor's stale-derivation
        logic is unaffected — this only adds DB persistence.
        """
        from .anomaly_event import AnomalyEvent, AnomalySeverity, AnomalyType
        from homeassistant.util import dt as _dt_util

        db = self.hass.data.get(_DOMAIN, {}).get("database")
        if db is None:
            return

        event = AnomalyEvent(
            coordinator="energy",
            type="energy.crosscheck_divergence",
            severity=AnomalySeverity.WARNING,
            anomaly_type=AnomalyType.POINT_IN_TIME,
            detected_at=_dt_util.utcnow().isoformat(),
            payload={
                "envoy_today_kwh": envoy_today_kwh,
                "our_delta_kwh": our_delta_kwh,
                "divergence_pct": round(divergence_pct, 2),
            },
            entity_id=self._entity_consumption_today,
        )
        await db.save_anomaly_event(event)

    # =========================================================================
    # v3.11.0 D1/D2: Energy History + External Conditions Logging
    # =========================================================================

    async def _log_energy_history_snapshot(self, decision: dict[str, Any]) -> None:
        """Log energy history snapshot to DB (every ~15 min).

        Values are instantaneous power in kW (converted from Envoy watts).
        DB columns are labeled "energy flows" historically but store point-in-time
        power readings at 15-min intervals.

        v3.13.1: Now populates all 19 columns including house_avg_temp,
        house_avg_humidity, deltas, rooms_occupied, outside_humidity, tou_period.
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            # v4.5.0 unit-consistency sweep: use the _w properties which
            # normalize Envoy kW/W firmware variants. Pre-v4.5.0 this site
            # divided the raw entity value by 1000, which silently broke if
            # the user's Envoy reported in kW (same bug class as v4.3.4
            # battery_power_w fix).
            solar_prod_w = self._battery.solar_production_w
            net_power_w = self._battery.net_power_w
            solar_prod_kw = solar_prod_w / 1000.0 if solar_prod_w is not None else None
            # ENVOY-PRODUCTION-STALE-1 D4-C: NULL-propagate on stale/absent CT.
            # Develop wrote a false 0.0 via `(net_power_w or 0)` whenever
            # net_power was None. Preserving None → DB writes NULL,
            # analytics can now distinguish "no import" from "sensor dead".
            if net_power_w is None:
                grid_import_kw = None
                solar_export_kw = None
            else:
                grid_import_kw = max(net_power_w, 0) / 1000.0
                solar_export_kw = abs(min(net_power_w, 0)) / 1000.0

            outside_temp = None
            outside_humidity = None
            # v4.7.x Cycle A: route through WeatherProviderManager (A4 migration)
            _active_weather_eid = self._get_active_weather_entity()
            weather_state = self.hass.states.get(_active_weather_eid) if _active_weather_eid else None
            if weather_state and weather_state.attributes:
                outside_temp = weather_state.attributes.get("temperature")
                outside_humidity = weather_state.attributes.get("humidity")

            # v4.5.0 unit-consistency: use total_consumption_w which
            # normalizes kW/W firmware variants. The historical
            # `total_consumption_kw` property is mis-named (returns raw
            # entity value, not always kW) — kept for back-compat callers.
            consumption_w = self.total_consumption_w
            consumption_kw = consumption_w / 1000.0 if consumption_w is not None else None

            # v3.13.1: Indoor averages from room coordinators
            house_avg_temp, house_avg_humidity = self._get_house_avg_climate()

            # v3.13.1: Compute deltas
            temp_delta = None
            if house_avg_temp is not None and outside_temp is not None:
                temp_delta = house_avg_temp - outside_temp
            humidity_delta = None
            if house_avg_humidity is not None and outside_humidity is not None:
                humidity_delta = house_avg_humidity - outside_humidity

            # v3.13.1: Occupied room count from presence coordinator
            rooms_occupied = self._get_occupied_room_count()

            # v3.13.1: TOU period
            tou_period = None
            try:
                tou_period = self._tou.get_current_period()
            except Exception:
                pass

            # v4.2.17 + §D3 (REV 4): unit sniff. If the slot is a kWh/Wh
            # DAILY counter (the Emporia case), the raw value is a daily
            # total, NOT a power. Read the tracker's cached kW instead;
            # if the tracker is cold leave grid_import_2 as None rather
            # than writing kWh-as-kW.
            grid_import_2_kw = None
            if self._grid_import_entity:
                gi_state = self.hass.states.get(self._grid_import_entity)
                if gi_state and gi_state.state not in ("unknown", "unavailable"):
                    try:
                        gi_val = float(gi_state.state)
                        uom = gi_state.attributes.get("unit_of_measurement", "W")
                        if uom in ("kWh", "Wh"):
                            # Counter slot — ask tracker for cached kW.
                            try:
                                cached = (
                                    self._billing._counters.last_net_kw()
                                    if self._billing is not None
                                    and self._billing._counters is not None
                                    else None
                                )
                            except Exception:  # noqa: BLE001
                                cached = None
                            if cached is not None:
                                grid_import_2_kw = max(cached, 0.0)
                            # else: leave None (do NOT mis-scale as kW).
                        elif uom == "kW":
                            grid_import_2_kw = max(gi_val, 0)
                        else:
                            # Assume watts
                            grid_import_2_kw = max(gi_val, 0) / 1000.0
                    except (ValueError, TypeError):
                        pass

            await db.log_energy_history({
                "solar_production": solar_prod_kw,
                "solar_export": solar_export_kw,
                "grid_import": grid_import_kw,
                "grid_import_2": grid_import_2_kw,
                "battery_level": self._battery.battery_soc,
                "whole_house_energy": consumption_kw,
                "rooms_energy_total": self._get_rooms_energy_total(),
                "outside_temp": outside_temp,
                "outside_humidity": outside_humidity,
                "house_avg_temp": house_avg_temp,
                "house_avg_humidity": house_avg_humidity,
                "temp_delta_outside": temp_delta,
                "humidity_delta_outside": humidity_delta,
                "rooms_occupied": rooms_occupied,
                "tou_period": tou_period,
            })
        except Exception as e:
            _LOGGER.warning("Failed to log energy history: %s", e)

    async def _log_external_conditions_snapshot(self) -> None:
        """Log external conditions snapshot to DB (every ~15 min).

        v3.13.1: occupied_room_count and occupied_zone_count now read from
        presence coordinator instead of being hardcoded to 0.
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            # v4.7.x Cycle A: route through WeatherProviderManager (A4 migration)
            _active_weather_eid = self._get_active_weather_entity()
            weather_state = self.hass.states.get(_active_weather_eid) if _active_weather_eid else None
            outside_temp = None
            outside_humidity = None
            weather_condition = None
            if weather_state:
                weather_condition = weather_state.state
                if weather_state.attributes:
                    outside_temp = weather_state.attributes.get("temperature")
                    outside_humidity = weather_state.attributes.get("humidity")

            # v4.5.0 unit-consistency: normalize via solar_production_w which
            # checks the entity's unit_of_measurement (kW vs W).
            solar_prod_w = self._battery.solar_production_w
            solar_prod_kw = solar_prod_w / 1000.0 if solar_prod_w is not None else None

            # v3.13.1: Read real occupancy counts from presence coordinator
            occupied_rooms, occupied_zones = self._get_occupancy_counts()

            await db.log_external_conditions({
                "outside_temp": outside_temp,
                "outside_humidity": outside_humidity,
                "weather_condition": weather_condition,
                "solar_production": solar_prod_kw,
                "forecast_high": self._cached_forecast_high,
                "forecast_low": self._cached_forecast_low,
                "occupied_room_count": occupied_rooms,
                "occupied_zone_count": occupied_zones,
            })
        except Exception as e:
            _LOGGER.warning("Failed to log external conditions: %s", e)

    async def _daily_db_cleanup(self) -> None:
        """Run daily DB cleanup for energy_history and external_conditions."""
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            await db.cleanup_energy_history(retention_days=180)
            await db.cleanup_external_conditions(retention_days=90)
        except Exception as e:
            _LOGGER.warning("Failed to run daily DB cleanup: %s", e)

    # =========================================================================
    # v4.3.0 D4: Arbitrage cycle accounting
    # =========================================================================

    # Round-trip efficiency assumption for Enphase IQ batteries.
    # Used to discount nominal savings since not all kWh imported at off-peak
    # is recoverable at peak (charge/discharge losses).
    # EC strategy revision build 2 fix-up 1: ONE number everywhere — the
    # per-home "Battery Efficiency" Number via the strategy accessor (was a
    # fixed 0.90 here). Savings rows store their computed $ and the RTE used
    # at write time (`_maybe_log_arbitrage_savings` / `_apply_arbitrage_tick`
    # → database rows), so past rows are not re-valued.
    @property
    def _ARBITRAGE_RTE(self) -> float:
        battery = getattr(self, "_battery", None)
        try:
            return float(battery.round_trip_efficiency)
        except Exception:  # noqa: BLE001 — no strategy (tests/boot) → default
            from .energy_const import ARBITRAGE_RTE
            return float(ARBITRAGE_RTE)

    def _get_battery_capacity_kwh(self) -> float:
        """Best-effort battery capacity in kWh.

        Reads the auto-derived Envoy battery_capacity entity (Wh) when
        available; remembers the last good value so an Envoy blip during
        arbitrage doesn't silently flip to the 40 kWh fallback mid-cycle.
        Logs a WARNING on first fallback so the user sees it.

        v4.3.1: battery_capacity entity has no production default — `eid` may
        be None when not configured (e.g., installs without battery). Treat
        same as unavailable: use cached value, then static fallback.
        """
        from .energy_forecast import BATTERY_TOTAL_CAPACITY_KWH_FALLBACK
        eid = self._battery._get_entity("battery_capacity")
        if eid is not None:
            state = self.hass.states.get(eid)
            if state is not None and state.state not in ("unknown", "unavailable"):
                try:
                    raw = float(state.state)
                    # Unit-consistency: Enphase Encharge reports capacity in
                    # Wh, but check uom rather than hardcoding the divisor so
                    # a kWh-reporting firmware/integration doesn't collapse
                    # capacity to ~0.04 kWh and silently flip to the static
                    # fallback (mirrors the _read_power_w kW/W guard).
                    uom = state.attributes.get("unit_of_measurement", "")
                    if uom in ("kWh", "kwh"):
                        cap = raw
                    else:
                        cap = raw / 1000.0  # Wh → kWh
                    self._cached_battery_capacity_kwh = cap
                    return cap
                except (ValueError, TypeError):
                    pass
        # Last-known-good wins over the static fallback
        cached = getattr(self, "_cached_battery_capacity_kwh", None)
        if cached is not None:
            return cached
        if not getattr(self, "_capacity_fallback_logged", False):
            _LOGGER.warning(
                "Battery capacity entity %s; using static fallback %.1f kWh "
                "for arbitrage savings math. ROI sensors will be approximate "
                "until Envoy reports capacity again.",
                eid or "(not configured)",
                BATTERY_TOTAL_CAPACITY_KWH_FALLBACK,
            )
            self._capacity_fallback_logged = True
        return BATTERY_TOTAL_CAPACITY_KWH_FALLBACK

    # Fix-up note (cycle #7): A-MEDIUM-2 flagged a mid_peak/peak asymmetry
    # in _get_displaced_rate (peak season returns peak rate, shoulder returns
    # mid_peak rate — asymmetric handling of the two displaced tiers). This
    # is pre-existing behavior, byte-frozen for cycle #7 (guarded by the
    # test-file SHA1). Do not modify without a dedicated cycle.
    def _get_displaced_rate(self, season: str) -> float:
        """Return the import rate this arbitrage cycle is displacing.

        Summer: peak rate (4-hour window 16:00–20:00).
        Shoulder/winter: mid_peak rate (no peak period exists).

        M7 / C2-MED-2: reads from the LIVE TOU engine (same source as the
        D1b rate-spread gate + buy-side `get_effective_import_rate`), so a
        custom `tou_rates.json` is respected end-to-end. Falls back to the
        static `PEC_TOU_RATES` const only if the live engine cannot
        resolve the schedule (conservative — keeps the prior shape).
        """
        rates = None
        if self._tou is not None:
            try:
                rates = self._tou._rates
            except Exception:  # noqa: BLE001
                rates = None
        if rates is None:
            from .energy_const import PEC_TOU_RATES
            rates = PEC_TOU_RATES
        season_data = rates.get(season, {}).get("periods", {})
        if season == "summer" and "peak" in season_data:
            return float(season_data["peak"]["import_rate"])
        if "mid_peak" in season_data:
            return float(season_data["mid_peak"]["import_rate"])
        # Defensive fallback — should never hit
        return self._tou.get_current_rate()

    async def _account_arbitrage_cycle(
        self, decision: dict[str, Any], period: str, season: str,
    ) -> None:
        """Persist a row in arbitrage_cycles when CHARGE was active and SOC rose.

        Idempotent: only writes when there's a positive SOC delta vs. the
        previous tick. Resets state when CHARGE phase ends.

        v4.5.0 D1: gate on `arbitrage_phase == "charge"` rather than the
        broader `arbitrage_active` (which is also True during HOLD). HOLD's
        SOC rise comes from solar overcharging, not grid charge — counting
        it as arbitrage-displaced kWh would inflate savings. The savings
        formula assumes off-peak grid kWh × (displaced − off-peak rate).
        """
        # Cycle EC/HC reboot pickup: ATTAIN is also a grid-charging phase
        # (peak-buffer catch-up). Bug Class #22 — count SOC delta during
        # ATTAIN toward arbitrage savings; the kWh delivered by grid during
        # off-peak displaces high-rate import the same way arbitrage CHARGE
        # does. Skipping ATTAIN here would silently under-report savings.
        from .energy_battery import ARBITRAGE_PHASE_ATTAIN, ARBITRAGE_PHASE_CHARGE
        if decision.get("arbitrage_phase") not in (
            ARBITRAGE_PHASE_CHARGE, ARBITRAGE_PHASE_ATTAIN,
        ):
            self._arbitrage_prev_soc = None
            return

        soc_now = decision.get("soc")
        if soc_now is None:
            return  # envoy blip — wait for next tick
        soc_now = float(soc_now)

        if self._arbitrage_prev_soc is None:
            # First tick of this arbitrage segment — capture baseline only
            self._arbitrage_prev_soc = soc_now
            _LOGGER.info(
                "Arbitrage cycle start: SOC=%.1f%%, peak_buffer_target=%s%%, season=%s",
                # EC strategy revision b1 (F2): log the effective target
                # the decision acted on (display stamp, never re-derived).
                soc_now, self._battery._display_buffer_target(), season,
            )
            return

        delta_soc = soc_now - self._arbitrage_prev_soc
        if delta_soc <= 0:
            # No charge this cycle (e.g., Enphase still ramping). Don't log a row.
            self._arbitrage_prev_soc = soc_now
            return

        # Fix-up pass (A-MED-1): during ATTAIN, exclude SOC-rise ticks where
        # the battery's grid-charge component is <= solar surplus — those
        # ticks are solar-driven, not arbitrage-displaced. Simplest defensible
        # method: skip the savings row when battery_power_w shows the battery
        # charging at or below current solar production (i.e. all charge
        # power could have come from solar). Documented in review ledger.
        if decision.get("arbitrage_phase") == ARBITRAGE_PHASE_ATTAIN:
            battery_w = self._battery.battery_power_w
            solar_w = self._battery.solar_production_w
            if (
                battery_w is not None
                and solar_w is not None
                and battery_w > 0  # actually charging
                and battery_w <= solar_w  # could be entirely solar
            ):
                # Solar-driven rise during ATTAIN — don't book as arbitrage.
                self._arbitrage_prev_soc = soc_now
                return

        capacity_kwh = self._get_battery_capacity_kwh()
        kwh_charged = (delta_soc / 100.0) * capacity_kwh

        # EC-COST-AND-FORECAST-MATH-1 D1: savings now accrue at DISCHARGE
        # time (_apply_arbitrage_tick). Charge ticks write no savings row;
        # the SOC log line stays. INV-SAV-1: no charge-time row after the
        # cutover.
        from .energy_const import ARBITRAGE_DISCHARGE_ACCRUAL_ENABLED
        if ARBITRAGE_DISCHARGE_ACCRUAL_ENABLED:
            prev_soc_for_log = self._arbitrage_prev_soc
            self._arbitrage_prev_soc = soc_now
            _LOGGER.info(
                "Arbitrage charge: SOC %.1f→%.1f (Δ%.1f), %.3f kWh charged "
                "(savings accrue at discharge)",
                prev_soc_for_log, soc_now, delta_soc, kwh_charged,
            )
            return

        off_peak_rate = self._tou.get_effective_import_rate()
        displaced_rate = self._get_displaced_rate(season)
        savings = kwh_charged * (displaced_rate - off_peak_rate) * self._ARBITRAGE_RTE

        # v4.3.0 Review C1 fix: ADVANCE the baseline BEFORE the DB write so a
        # transient DB failure (lock contention, write timeout) doesn't cause
        # the next tick to double-count kWh against a stale prev_soc.
        # Snapshot the prior value for the log and the DB row.
        prev_soc_for_log = self._arbitrage_prev_soc
        self._arbitrage_prev_soc = soc_now

        if savings < 0:
            # Defensive — displaced should be > off-peak; if not, don't log
            # (would corrupt counterfactual math). Baseline already advanced.
            return

        # v4.5.20: bare `DOMAIN` was undefined — module-level import is
        # aliased as `_DOMAIN` (line 30, for lambda closures). Use the
        # alias here. This bug had been silently swallowed at debug level
        # in the outer _async_decision_cycle since the arbitrage feature
        # shipped — every cycle threw NameError, arbitrage savings rows
        # never landed in DB. Caught by v4.5.20 swallow escalation on
        # the FIRST cycle after deploy. Two affected sites (here + line 1694).
        database = self.hass.data.get(_DOMAIN, {}).get("database")
        if database is not None:
            from homeassistant.util import dt as dt_util
            await database.save_arbitrage_cycle(
                timestamp=dt_util.utcnow().isoformat(),
                soc_before=prev_soc_for_log,
                soc_after=soc_now,
                kwh_charged=kwh_charged,
                off_peak_rate=off_peak_rate,
                displaced_rate=displaced_rate,
                round_trip_efficiency=self._ARBITRAGE_RTE,
                savings=savings,
                season=season,
            )

        _LOGGER.info(
            "Arbitrage cycle: SOC %.1f→%.1f (Δ%.1f), %.3f kWh charged, "
            "off-peak $%.4f → displaced $%.4f, RTE %.2f, savings $%.4f",
            prev_soc_for_log, soc_now, delta_soc, kwh_charged,
            off_peak_rate, displaced_rate, self._ARBITRAGE_RTE, savings,
        )

    # =========================================================================
    # Energy Savings Unification (cycle #7)
    # =========================================================================

    async def _load_savings_baselines(self) -> None:
        """One-shot: load or seed lifetime baselines for each component.

        Called from the peak-avoidance accumulator on first tick. Idempotent —
        subsequent calls short-circuit via `_savings_baselines_loaded`.

        On first run:
          * arbitrage baseline = current `arbitrage_cycles` total (so the
            existing months of history are preserved even if rows are ever
            pruned).
          * peak_avoidance + kwh_avoided baselines = 0.
        """
        if self._savings_baselines_loaded:
            return
        database = self.hass.data.get(_DOMAIN, {}).get("database")
        if database is None:
            return
        try:
            from homeassistant.util import dt as _dtu
            now_iso = _dtu.utcnow().isoformat()

            # Arbitrage — back-fill from the existing rollup.
            # B-MEDIUM-2 (fix-up note): prune-before-seed race — if the
            # arbitrage_cycles rollup is pruned BEFORE this seed runs (first
            # boot after prune), the captured baseline is smaller than the
            # true lifetime. Acceptable: seeds only on first boot after this
            # cycle deploys; live house captures full history. No fix.
            arb = await database.get_savings_baseline("arbitrage")
            if arb is None:
                total = await database.query_arbitrage_savings_total()
                arb = {
                    "baseline_usd": float((total or {}).get("savings", 0.0)),
                    "baseline_kwh": float((total or {}).get("kwh_charged", 0.0)),
                    "first_recorded_iso": now_iso,
                }
                await database.save_savings_baseline(
                    "arbitrage",
                    arb["baseline_usd"], arb["baseline_kwh"], now_iso,
                )
                _LOGGER.info(
                    "Savings lifetime baseline seeded: arbitrage=$%.2f "
                    "(%.3f kWh) at %s",
                    arb["baseline_usd"], arb["baseline_kwh"], now_iso,
                )
            self._savings_baselines["arbitrage"] = arb

            for comp in ("peak_avoidance", "kwh_avoided"):
                row = await database.get_savings_baseline(comp)
                if row is None:
                    row = {
                        "baseline_usd": 0.0,
                        "baseline_kwh": 0.0,
                        "first_recorded_iso": now_iso,
                    }
                    await database.save_savings_baseline(
                        comp, 0.0, 0.0, now_iso,
                    )
                    _LOGGER.info(
                        "Savings lifetime baseline seeded: %s at %s",
                        comp, now_iso,
                    )
                self._savings_baselines[comp] = row

            self._savings_baselines_loaded = True
        except Exception:  # noqa: BLE001
            # B-MEDIUM-1 (fix-up): on persistent DB failure, mark loaded
            # anyway so we don't retry 3 reads + 3 writes every 5-min tick
            # forever. Sensors render baseline=0 via the max() guard —
            # correct fallback. A subsequent restart re-tries seeding.
            self._savings_baselines_loaded = True
            _LOGGER.warning(
                "load_savings_baselines failed — proceeding with empty "
                "baselines (lifetime sensors render live-only until next "
                "restart)",
                exc_info=True,
            )

    async def _accumulate_peak_avoidance(
        self, period: str | None, season: str,
    ) -> None:
        """One tick of peak-avoidance accumulation.

        Reads solar / battery / grid-net snapshots and delegates to the
        `PeakAvoidanceTracker`. Wrapped in try/except by the caller; also
        guards each state read internally so a stale/missing sensor makes
        this tick a no-op rather than raising.
        """
        await self._load_savings_baselines()
        from homeassistant.util import dt as _dtu

        try:
            solar_w = self._battery.solar_production_w
        except Exception:  # noqa: BLE001
            solar_w = None
        try:
            battery_w = self._battery.battery_power_w
        except Exception:  # noqa: BLE001
            battery_w = None
        try:
            net_kw = self._billing._get_net_power()
        except Exception:  # noqa: BLE001
            net_kw = None
        now = _dtu.now()
        try:
            effective_rate = self._tou.get_effective_import_rate(now)
        except Exception:  # noqa: BLE001
            return

        # D2: `displaced_rate` dropped — battery-served kWh earn no PA
        # credit in any period. D1: the tracker is the single integrator;
        # its per-tick battery kWh feed the arbitrage inventory.
        tick = self._peak_avoidance.accumulate(
            now=now,
            solar_kw=(solar_w / 1000.0) if solar_w is not None else None,
            battery_power_kw=(battery_w / 1000.0) if battery_w is not None else None,
            net_import_kw=net_kw,
            effective_rate=effective_rate,
            period=period,
        )
        await self._apply_arbitrage_tick(tick, period, season, now)

    # =========================================================================
    # EC-COST-AND-FORECAST-MATH-1 D1: discharge-time arbitrage savings (B2)
    # =========================================================================

    def _arb_offpeak_basis(self, now) -> float:
        """Season's off-peak effective rate, live from the TOU engine."""
        return float(self._tou.get_offpeak_effective_import_rate(now))

    def _arb_soc_cap_kwh(self) -> float | None:
        """SOC × capacity (kWh), or None when SOC is unknown."""
        try:
            soc = self._battery.battery_soc
        except Exception:  # noqa: BLE001
            soc = None
        if soc is None:
            return None
        return max(0.0, float(soc)) / 100.0 * self._get_battery_capacity_kwh()

    async def _ensure_arbitrage_inventory_loaded(self, now) -> None:
        """One-shot restore of the B2 inventory + cutover key (§4.1, D1).

        Missing / corrupt / older than ARBITRAGE_INVENTORY_MAX_AGE_H →
        seed ``SOC × capacity`` at the off-peak effective basis. Writes the
        cutover key once (never overwritten).
        """
        if getattr(self, "_arb_inventory_loaded", False):
            return
        import json as _json
        from homeassistant.util import dt as _dtu
        from .energy_billing import ArbitrageInventory
        from .energy_const import (
            ARBITRAGE_DISCHARGE_CUTOVER_STATE_KEY,
            ARBITRAGE_INVENTORY_MAX_AGE_H,
            ARBITRAGE_INVENTORY_STATE_KEY,
        )
        database = self.hass.data.get(_DOMAIN, {}).get("database")
        restored: ArbitrageInventory | None = None
        if database is not None:
            try:
                raw = await database.restore_energy_state_with_age(
                    ARBITRAGE_INVENTORY_STATE_KEY,
                    max_age_hours=ARBITRAGE_INVENTORY_MAX_AGE_H,
                )
            except Exception:  # noqa: BLE001
                # B1: a transient READ failure is not "absent" — stay
                # unloaded (no save can fire) and retry next tick, so a good
                # stored row is never overwritten by a fresh seed.
                _LOGGER.debug("arbitrage inventory restore failed", exc_info=True)
                return
            try:
                if raw:
                    data = _json.loads(raw)
                    kwh = float(data["kwh"])
                    cost = float(data["cost_usd"])
                    if kwh >= 0 and cost >= 0:
                        restored = ArbitrageInventory(kwh, cost)
            except Exception:  # noqa: BLE001 — corrupt = absent
                restored = None
            try:
                existing = await database.restore_energy_state(
                    ARBITRAGE_DISCHARGE_CUTOVER_STATE_KEY
                )
                if not existing:
                    await database.save_energy_state(
                        ARBITRAGE_DISCHARGE_CUTOVER_STATE_KEY,
                        _dtu.utcnow().isoformat(),
                    )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("arbitrage cutover key write failed", exc_info=True)
        if restored is None:
            cap = self._arb_soc_cap_kwh()
            if cap is None:
                # B1: SOC unknown — seeding 0 would later be saved over the
                # stored row. Stay unloaded; retry next tick.
                return
            restored = ArbitrageInventory(cap, cap * self._arb_offpeak_basis(now))
            _LOGGER.info(
                "Arbitrage inventory seeded from SOC: %.2f kWh at off-peak "
                "effective basis", cap,
            )
        self._arb_inventory = restored
        self._arb_inventory_loaded = True

    async def _save_arbitrage_inventory(self) -> None:
        """Persist the inventory (energy_state, via the write queue)."""
        if not getattr(self, "_arb_inventory_loaded", False):
            return
        database = self.hass.data.get(_DOMAIN, {}).get("database")
        if database is None:
            return
        import json as _json
        from homeassistant.util import dt as _dtu
        from .energy_const import ARBITRAGE_INVENTORY_STATE_KEY
        try:
            await database.save_energy_state(
                ARBITRAGE_INVENTORY_STATE_KEY,
                _json.dumps(self._arb_inventory.to_dict(_dtu.utcnow().isoformat())),
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("arbitrage inventory save failed", exc_info=True)

    async def _apply_arbitrage_tick(
        self, tick: dict[str, float] | None, period: str | None, season: str,
        now,
    ) -> None:
        """Apply one tracker tick to the inventory; book discharge savings.

        Order: charge adds → displaced-period savings at the current average
        (drain at average never moves it) → drain total discharge → SOC cap.
        Every rate is read live from the TOU engine (INV-RATE-1).
        """
        from .energy_const import (
            ARBITRAGE_COST_BASIS_MODE,
            ARBITRAGE_DISCHARGE_ACCRUAL_ENABLED,
            ARBITRAGE_INVENTORY_MIN_KWH,
            ARBITRAGE_INVENTORY_SAVE_EVERY_TICKS,
        )
        if not ARBITRAGE_DISCHARGE_ACCRUAL_ENABLED or tick is None:
            return
        from .energy_billing import discharge_savings_usd
        await self._ensure_arbitrage_inventory_loaded(now)
        if not getattr(self, "_arb_inventory_loaded", False):
            return  # B1: restore pending (read failed / SOC unknown)
        inv = self._arb_inventory
        offpeak = self._arb_offpeak_basis(now)

        grid_kwh = tick.get("charge_kwh_grid", 0.0)
        solar_kwh = tick.get("charge_kwh_solar", 0.0)
        unsplit_kwh = tick.get("charge_kwh_unsplit", 0.0)
        discharge_kwh = tick.get("discharge_kwh", 0.0)
        served_kwh = tick.get("battery_served_kwh", 0.0)
        exported_kwh = tick.get("battery_exported_kwh", 0.0)

        if grid_kwh > 0:
            inv.add(grid_kwh, float(self._tou.get_effective_import_rate(now)))
        if solar_kwh > 0:
            inv.add(solar_kwh, float(self._tou.get_export_rate(now)))
        if unsplit_kwh > 0:
            inv.add(unsplit_kwh, offpeak)

        row: dict[str, Any] | None = None
        export_row: dict[str, Any] | None = None
        # EC build 2 (§11b): battery-to-grid kWh (R3b DTG) earn the EXPORT
        # rate of the moment against the same inventory basis / RTE, booked
        # as their own discharge row (basis_source "<source>:export").
        # Fix-up B-MED-4: only when THIS tick's DTG desire was ON (a skewed
        # sensor read with export off books nothing), positive rows only.
        _cap = getattr(self, "_dtg_tick_capture", None) or (False,)
        if (
            above_bottom_rate(self._tou, season, period) and exported_kwh > 0
            and bool(_cap[0])
        ):
            if ARBITRAGE_COST_BASIS_MODE == "inventory":
                x_basis = inv.avg_basis(ARBITRAGE_INVENTORY_MIN_KWH)
                x_source = "inventory"
                if x_basis is None:
                    x_basis, x_source = offpeak, "empty_fallback"
            else:
                x_basis, x_source = offpeak, "offpeak_effective"
            x_rate = float(self._tou.get_export_rate(now))
            x_sav = discharge_savings_usd(
                exported_kwh, x_rate, x_basis, self._ARBITRAGE_RTE,
            )
            if x_sav > 0:
                export_row = {
                    "kwh_discharged": exported_kwh,
                    "off_peak_rate": x_basis,
                    "displaced_rate": x_rate,
                    "savings": x_sav,
                    "basis_source": f"{x_source}:export",
                }
        # EC leftovers D4: displaced = the passed period above the bottom rate.
        if above_bottom_rate(self._tou, season, period) and served_kwh > 0:
            if ARBITRAGE_COST_BASIS_MODE == "inventory":
                basis = inv.avg_basis(ARBITRAGE_INVENTORY_MIN_KWH)
                source = "inventory"
                if basis is None:
                    basis, source = offpeak, "empty_fallback"
            else:
                basis, source = offpeak, "offpeak_effective"
            displaced = float(self._tou.get_effective_import_rate(now))
            savings = discharge_savings_usd(
                served_kwh, displaced, basis, self._ARBITRAGE_RTE,
            )
            # Signed (operator 2026-11-02): a loss books a negative row so
            # today/cycle/lifetime sums carry it. Exactly 0 writes nothing.
            if savings != 0:
                row = {
                    "kwh_discharged": served_kwh,
                    "off_peak_rate": basis,
                    "displaced_rate": displaced,
                    "savings": savings,
                    "basis_source": source,
                }

        inv.drain(discharge_kwh)
        inv.cap(self._arb_soc_cap_kwh())

        if grid_kwh > 0 or solar_kwh > 0 or unsplit_kwh > 0 or discharge_kwh > 0:
            self._arb_inventory_changed_ticks = (
                getattr(self, "_arb_inventory_changed_ticks", 0) + 1
            )
            if (
                self._arb_inventory_changed_ticks
                % ARBITRAGE_INVENTORY_SAVE_EVERY_TICKS == 0
            ):
                await self._save_arbitrage_inventory()

        rows = [r for r in (row, export_row) if r is not None]
        if not rows:
            return
        database = self.hass.data.get(_DOMAIN, {}).get("database")
        if database is None:
            return
        from homeassistant.util import dt as _dtu
        for r in rows:
            await database.save_arbitrage_cycle(
                timestamp=_dtu.as_utc(now).isoformat(),
                soc_before=None,
                soc_after=None,
                kwh_charged=0.0,
                off_peak_rate=r["off_peak_rate"],
                displaced_rate=r["displaced_rate"],
                round_trip_efficiency=self._ARBITRAGE_RTE,
                savings=r["savings"],
                season=season,
                accrual="discharge",
                kwh_discharged=r["kwh_discharged"],
                basis_source=r["basis_source"],
            )

    @property
    def peak_avoidance_status(self) -> dict[str, Any]:
        """Snapshot of peak-avoidance accumulators for sensors."""
        return self._peak_avoidance.get_status()

    @property
    def savings_baselines(self) -> dict[str, dict]:
        """Loaded lifetime baselines keyed by component."""
        return dict(self._savings_baselines)

    async def _refresh_arbitrage_status_cache(self) -> None:
        """Refresh DB-derived savings rollups for synchronous sensor reads.

        Runs once per decision tick (5 min). Five queries — small + indexed
        on timestamp; cost is dominated by the connection open.

        v4.3.0 Review L24: the cache is **sticky on failure** by design. The
        success-path assignment to ``self._arbitrage_status_cache`` only runs
        after all 5 queries return; on any exception we log DEBUG and bail
        out, leaving the prior (slightly-stale) cache in place. This is
        preferred over clearing on failure (which would cause sensor flicker
        every transient DB-lock event). No retry loop is added because
        per-query timeout is already 5s and a fast retry rarely succeeds; an
        extra round-trip would risk blowing the decision-tick budget.

        v4.3.0 Review M12: log refresh latency at DEBUG so future reviews can
        see if it grows beyond the decision-tick budget.
        """
        # v4.5.20: use module-level _DOMAIN alias (line 30) instead of
        # bare `DOMAIN` which was undefined. See _account_arbitrage_cycle
        # for the full bug story.
        database = self.hass.data.get(_DOMAIN, {}).get("database")
        if database is None:
            return
        import time
        _t_start = time.monotonic()
        try:
            from homeassistant.util import dt as dt_util
            now = dt_util.now()
            # "Today" = since local midnight, expressed as UTC ISO for the
            # timestamp comparison in the DB (we store UTC).
            today_local_midnight = now.replace(
                hour=0, minute=0, second=0, microsecond=0,
            )
            today_utc_iso = dt_util.as_utc(today_local_midnight).isoformat()

            # "This cycle" = since bill cycle start day, local midnight.
            # v4.3.0 Review H4/H5 fix: use dt_util.parse_datetime which handles
            # tz-aware ISO strings; fall back to fromisoformat only for naive
            # date strings (YYYY-MM-DD), and explicitly localize via dt_util
            # rather than `replace(tzinfo=now.tzinfo)` which is fragile across
            # DST and historical-tz boundaries.
            cycle_start_iso = today_utc_iso
            try:
                billing = self.billing_status or {}
                cycle_start_str = billing.get("cycle_start_date")
                if cycle_start_str:
                    parsed = dt_util.parse_datetime(cycle_start_str)
                    if parsed is None:
                        # Naive YYYY-MM-DD — interpret as local-midnight via dt_util
                        from datetime import datetime as _dt
                        parsed_naive = _dt.fromisoformat(cycle_start_str)
                        if parsed_naive.tzinfo is None:
                            parsed_naive = parsed_naive.replace(
                                hour=0, minute=0, second=0, microsecond=0,
                            )
                            parsed = dt_util.as_local(
                                parsed_naive.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
                            )
                    if parsed is not None:
                        cycle_start_local = dt_util.as_local(parsed).replace(
                            hour=0, minute=0, second=0, microsecond=0,
                        )
                        cycle_start_iso = dt_util.as_utc(cycle_start_local).isoformat()
            except Exception:
                # v4.5.20: was debug. Inner step inside _refresh_arbitrage_status_cache.
                # Falling through to today_utc_iso is the recoverable default,
                # so this stays at WARNING (caller can still compute cycle stats
                # with the fallback timestamp).
                _LOGGER.warning(
                    "Arbitrage: cycle_start parse fell through",
                    exc_info=True,
                )

            # EC-COST-AND-FORECAST-MATH-1 D1: today / cycle / last / pace
            # read discharge-time rows only (legacy charge-time cents drop
            # out); lifetime = baseline + ALL rows (history kept).
            from .energy_const import ARBITRAGE_DISCHARGE_ACCRUAL_ENABLED
            accrual = "discharge" if ARBITRAGE_DISCHARGE_ACCRUAL_ENABLED else None
            today = await database.query_arbitrage_savings_since(
                today_utc_iso, accrual=accrual,
            )
            cycle = await database.query_arbitrage_savings_since(
                cycle_start_iso, accrual=accrual,
            )
            total = await database.query_arbitrage_savings_total()
            last_cycle = await database.query_arbitrage_last_cycle(accrual=accrual)
            pace = await database.query_arbitrage_pace_recent(
                days=7, accrual=accrual,
            )

            self._arbitrage_status_cache = {
                "today": today,
                "cycle": cycle,
                "total": total,
                "last_cycle": last_cycle,
                "pace": pace,
            }
            _LOGGER.debug(
                "Arbitrage cache refresh: %.3fs (5 queries)",
                time.monotonic() - _t_start,
            )
        except Exception:
            # v4.5.20: was debug — HIGH-severity periodic-closure shape per
            # the v4.5.17 audit. If this throws, every subsequent arbitrage
            # status sensor reading is stale; user can't tell anything's wrong
            # without DB inspection. Escalate to WARNING + exc_info.
            _LOGGER.warning(
                "Arbitrage status cache refresh failed — sensors will read "
                "stale until next successful refresh",
                exc_info=True,
            )

    @property
    def arbitrage_status(self) -> dict[str, Any]:
        """v4.3.0 D4: Cached savings rollup for sensor consumption.

        Refreshed each decision tick. Empty {} until first refresh.
        """
        return dict(self._arbitrage_status_cache)

    @property
    def arbitrage_round_trip_efficiency(self) -> float:
        """RTE assumption used in savings math (constant for v4.3.0)."""
        return self._ARBITRAGE_RTE

    # =========================================================================
    # v3.11.0 C1: EVSE Battery Hold
    # =========================================================================

    def _is_any_evse_charging(self) -> bool:
        """Check if any EVSE is actively charging (power > threshold)."""
        for evse_id in self._ev._evse:
            state = self._ev._get_evse_state(evse_id)
            if state.get("charging", False):
                return True
        return False

    # ------------------------------------------------------------------
    # WIGTON-EVSE-EVIQO-1 — charger-only profile predicates
    # (see PLANNING_ec_charger_only_profile.md §2/§3)
    # ------------------------------------------------------------------
    def _apply_charger_only_profile(self, ec: dict) -> None:
        """Compute `battery_configured` + the rate-plan gate and push them.

        Owners that read the flags: BatteryStrategy (`_battery_configured`,
        battery pages), EVChargerController / SmartPlugController
        (`_actuation_permitted`, `_battery_configured`), PoolOptimizer and
        SolarFollowController (`_actuation_permitted`). Defaults on those
        classes are the permissive values, so an owner built without this
        call behaves exactly as before.
        """
        from .energy_const import (
            RATE_PLAN_SOURCE_NONE,
            RATE_PLAN_SOURCE_RATE_FILE,
            battery_configured_from,
            rate_plan_none_overridden_by_battery,
            resolve_rate_plan_source,
        )
        self._battery_configured = battery_configured_from(ec)
        self._rate_plan_source = resolve_rate_plan_source(ec)
        if rate_plan_none_overridden_by_battery(ec):
            # Fix-up (Review B #1): `none` is not valid with a battery (the
            # options flow rejects it). A stored one resolved to `legacy`;
            # say so once per EC construction (computed once, here).
            _LOGGER.warning(
                "Energy: rate plan 'none' is stored but a home battery is "
                "configured — using 'legacy' (a battery needs a rate plan; "
                "choose the rate file or the built-in plan in the Energy "
                "options)",
            )
        _file_ok = getattr(self._tou, "file_status", None) == "ok"
        # `rate_file` fails CLOSED on a missing / rejected file (never PEC).
        self._rate_plan_none = (
            self._rate_plan_source == RATE_PLAN_SOURCE_NONE
            or (self._rate_plan_source == RATE_PLAN_SOURCE_RATE_FILE
                and not _file_ok)
        )
        _permitted = not self._rate_plan_none
        for _owner, _attrs in (
            (getattr(self, "_battery", None), ("_battery_configured",)),
            (getattr(self, "_ev", None),
             ("_actuation_permitted", "_battery_configured")),
            (getattr(self, "_smart_plugs", None),
             ("_actuation_permitted", "_battery_configured")),
            (getattr(self, "_pool", None), ("_actuation_permitted",)),
            (getattr(self, "_solar_follow", None),
             ("_actuation_permitted", "_battery_configured")),
        ):
            if _owner is None:
                continue
            for _a in _attrs:
                setattr(_owner, _a, (
                    self._battery_configured if _a == "_battery_configured"
                    else _permitted
                ))
        if not self._battery_configured or self._rate_plan_none:
            _LOGGER.info(
                "Energy: charger-only profile — battery_configured=%s "
                "rate_plan_source=%s evse_control_permitted=%s",
                self._battery_configured, self._rate_plan_source, _permitted,
            )

    @property
    def battery_configured(self) -> bool:
        """True iff a battery-presence key is configured (plan §2)."""
        return getattr(self, "_battery_configured", True) is not False

    @property
    def rate_plan_source(self) -> str:
        """The configured rate-plan source (absent key = legacy)."""
        return getattr(self, "_rate_plan_source", "legacy")

    @property
    def evse_control_permitted(self) -> bool:
        """False when the house has no usable rate plan (`none`, or
        `rate_file` with a missing / rejected file): no rate-driven
        actuation of any EVSE / plug / pool, neutral HVAC constraint."""
        return getattr(self, "_rate_plan_none", False) is not True

    # WIGTON-EVSE-EVIQO-1 fix-up (Review B #2, suppression needs a
    # discharge). Rate plan `none` (or `rate_file` failing closed) closes
    # every rate-driven owner and the `_execute_service_action` backstop, so
    # a hold URA itself placed BEFORE (DB-restored `_paused_by_us` etc., a
    # solar-follow throttle) would never be undone: the owner that would
    # release it no longer runs, and its turn_on would hit the backstop.
    # The discharge: release each such hold ONCE and clear its bookkeeping.
    # Level-triggered on non-empty bookkeeping (nothing can add to it under
    # `none`, so each restored hold is released exactly once; a restore that
    # lands after the first tick is still caught). Never runs when actuation
    # is permitted (Madrone: legacy).
    _OWN_HOLD_EV_SETS: tuple[str, ...] = (
        "_paused_by_us", "_paused_by_grid_cap", "_paused_by_battery_drain",
        "_paused_by_fill_priority", "_paused_by_arbitrage",
        "_paused_by_blind_window", "_paused_by_dp",
    )
    _OWN_HOLD_PLUG_SETS: tuple[str, ...] = (
        "_paused_by_us", "_paused_by_battery_drain", "_paused_by_fill_priority",
    )
    async def _dispatch_own_release(
        self, action_spec: dict[str, Any], *, reason: str,
    ) -> bool:
        """Send ONE command that undoes URA's OWN earlier hold, bypassing the
        rate-plan backstop explicitly (raw service call).

        Not a rate decision: it hands a charger / plug / current limit back
        to the state it had before URA acted. Only the release services
        (`switch.turn_on`, `number.set_value`) take this path; anything else
        goes through `_execute_service_action`, backstop included. Returns
        True when the call was sent without raising.
        """
        service = action_spec.get("service", "")
        target = action_spec.get("target", "")
        # Release services only, never a battery entity: anything else takes
        # the normal path (backstop included).
        if (
            service not in ("switch.turn_on", "number.set_value")
            or target in _battery_command_targets(self)
        ):
            await self._execute_service_action(action_spec)
            return False
        domain, svc = service.split(".", 1)
        svc_data = {**(action_spec.get("data") or {})}
        if target and "entity_id" not in svc_data:
            svc_data["entity_id"] = target
        try:
            await self.hass.services.async_call(domain, svc, svc_data, blocking=True)
        except Exception as e:  # noqa: BLE001
            _LOGGER.warning(
                "Energy: own-hold release %s on %s failed (%s): %s",
                service, target, reason, e,
            )
            return False
        _LOGGER.info(
            "Energy: released URA's own hold — %s on %s (%s; no rate plan)",
            service, target, reason,
        )
        return True

    _hazard_shed_at: float | None = None

    def _hazard_shed_held_no_rate_plan(self) -> bool:
        """True while a safety-hazard load shed is inside its hold window
        (`HAZARD_SHED_HOLD_NO_RATE_PLAN_S`). Discharge: the window expiry,
        after which the `none` branch of `_update_load_shedding` releases
        every tier through the restore path; the stamp is in memory only,
        so a restart releases at the first tick (same as the window
        expiring)."""
        import time as _time_h
        from .energy_const import HAZARD_SHED_HOLD_NO_RATE_PLAN_S
        at = getattr(self, "_hazard_shed_at", None)
        if at is None:
            return False
        if _time_h.monotonic() - at < HAZARD_SHED_HOLD_NO_RATE_PLAN_S:
            return True
        self._hazard_shed_at = None
        return False

    async def _release_own_holds_for_no_rate_plan(self) -> list[str]:
        """Under rate plan `none`, release every EVSE / plug pause URA itself
        still holds and the solar-follow throttle, once. Returns the entity
        ids a release command was sent to (empty when nothing was held or
        actuation is permitted).

        A device also held by load shedding is left to the load-shed release
        (`_update_load_shedding`, same tick, which honours its own
        was-on-at-shed rule). A device already ON gets no command. A hold is
        dropped only after its release call succeeded (or nothing needed
        sending); a failed call keeps it for the next tick.

        Battery-absent houses ONLY (review fix-up 2): at a battery house
        `_rate_plan_none` can be True through a `rate_file` that failed
        closed while the battery strategy still runs, and a restored
        arbitrage / drain / fill-priority / blind-window hold released raw
        mid grid-charge is the breaker case. There nothing is released.
        """
        if getattr(self, "_rate_plan_none", False) is not True:
            return []
        if getattr(self, "_battery_configured", True) is not False:
            return []
        if getattr(self, "_observation_mode", False):
            return []
        sent: list[str] = []
        ev = getattr(self, "_ev", None)
        if ev is not None:
            held: set[str] = set()
            for _attr in self._OWN_HOLD_EV_SETS:
                held |= set(getattr(ev, _attr, ()) or ())
            def _drop_ev(_id: str) -> None:
                for _attr in self._OWN_HOLD_EV_SETS:
                    _s = getattr(ev, _attr, None)
                    if _s is not None:
                        _s.discard(_id)

            for evse_id in sorted(held):
                switch_entity = (ev._evse.get(evse_id, {}) or {}).get("switch")
                if (
                    evse_id in (getattr(ev, "_paused_by_load_shed", ()) or ())
                    or not switch_entity
                    or ev._get_evse_state(evse_id).get("is_on")
                ):
                    _drop_ev(evse_id)
                    continue
                if await self._dispatch_own_release(
                    {"service": "switch.turn_on", "target": switch_entity,
                     "data": {}},
                    reason="evse_hold_release",
                ):
                    _drop_ev(evse_id)
                    sent.append(switch_entity)
            # Intent-only bookkeeping (no command): nothing may act on it
            # under `none`, so it must not survive to a later plan change.
            for _attr in ("_proactive_offpeak_holds", "_excess_solar_active"):
                _s = getattr(ev, _attr, None)
                if _s:
                    _s.clear()
        plugs = getattr(self, "_smart_plugs", None)
        if plugs is not None:
            held_p: set[str] = set()
            for _attr in self._OWN_HOLD_PLUG_SETS:
                held_p |= set(getattr(plugs, _attr, ()) or ())
            def _drop_plug(_id: str) -> None:
                for _attr in self._OWN_HOLD_PLUG_SETS:
                    _s = getattr(plugs, _attr, None)
                    if _s is not None:
                        _s.discard(_id)

            for entity_id in sorted(held_p):
                st = self.hass.states.get(entity_id)
                if (
                    entity_id in (getattr(plugs, "_paused_by_load_shed", ()) or ())
                    or (st is not None and st.state == "on")
                ):
                    _drop_plug(entity_id)
                    continue
                if await self._dispatch_own_release(
                    {"service": "switch.turn_on", "target": entity_id,
                     "data": {}},
                    reason="plug_hold_release",
                ):
                    _drop_plug(entity_id)
                    sent.append(entity_id)
            _s = getattr(plugs, "_proactive_offpeak_holds", None)
            if _s:
                _s.clear()
        sf = getattr(self, "_solar_follow", None)
        if sf is not None:
            try:
                sent.extend(await sf.release_own_limits_no_rate_plan())
            except Exception:  # noqa: BLE001
                _LOGGER.warning(
                    "Energy: solar-follow own-limit release raised",
                    exc_info=True,
                )
        return sent

    # ------------------------------------------------------------------
    # Blind-window EVSE guard — public accessors (D1)
    # (see PLANNING_ec_blind_window_evse_guard.md)
    # ------------------------------------------------------------------
    @property
    def blind_hold_active(self) -> bool:
        """True iff Envoy is unavailable AND SOC unresolved on all tiers.

        Mirrors the existing local computation at `_dp_decision_tick`
        (`(not envoy_available) and battery_soc is None`) but as a
        public property so `energy_pool` may consult it without reaching
        into private state.

        Fix-up D-LOW-3 (Batch 5) — FAIL-CLOSED on exception. The prior
        `env_ok = True` fallback was fail-OPEN for a battery-protection
        guard: an exception reading `envoy_available` would report the
        Envoy as HEALTHY and the guard would refuse to engage even
        under a real outage. The safer direction for a battery-protection
        guard is "assume the worst" — treat an unreadable env_ok as
        `False` (Envoy assumed down), which combined with an unreadable
        SOC (also None) yields `blind_hold_active=True` and the guard
        may engage. If the reserve write path is separately verifiable,
        the guard's second predicate (`reserve_write_verifiable`) will
        still short-circuit the false-positive engagement — so worst
        case under this exception path is one tick of over-conservative
        protection, not a silent ensure-on. WARNING is logged so a
        recurring exception is observable in ops.

        WIGTON-EVSE-EVIQO-1 D1: a house with no battery configured is never
        blind-held (the guard has no battery to protect; with no Envoy both
        legs would read True forever).
        """
        if getattr(self, "_battery_configured", True) is False:
            return False
        try:
            env_ok = bool(self._battery.envoy_available)
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "blind_hold_active: envoy_available read raised; assuming "
                "Envoy DOWN (fail-closed)", exc_info=True,
            )
            env_ok = False
        try:
            soc = self._battery.battery_soc
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "blind_hold_active: battery_soc read raised; assuming "
                "SOC unresolved (fail-closed)", exc_info=True,
            )
            soc = None
        return (not env_ok) and soc is None

    # Fix-up B7 (Batch 5) — DP-tick snapshot of blind_hold_active.
    # The DP tick computes the same predicate locally at ~line 4064
    # (`_env_ok`/`_bat_soc` snapshot). Threading that snapshot in here
    # gives the GUARD path a single per-tick truth (avoids the guard
    # re-reading Envoy state during the same tick and observing a
    # different result). Non-tick consumers keep reading the property
    # directly (the sensor attrs, etc.). Authority contract:
    #   * DURING a DP tick: `blind_hold_active_snapshot()` is authoritative.
    #   * OUTSIDE a DP tick: `blind_hold_active` property is authoritative.
    def _record_blind_hold_snapshot(self, is_blind_hold: bool) -> None:
        """Called from the DP tick with the tick's computed is_blind_hold.

        Stores the value + a monotonic timestamp; the snapshot is only
        consulted within a bounded staleness window (one decision tick)
        so a stale snapshot never leaks into a fresh tick.
        """
        import time as _time
        self._blind_hold_snapshot = (bool(is_blind_hold), _time.monotonic())

    def blind_hold_active_snapshot(self, max_age_s: float = 30.0) -> bool:
        """Return the DP tick's snapshot if fresh; else the property.

        The GUARD path (energy_pool.py) uses this method so both the
        DP tick and the guard see the SAME blind_hold_active value
        within a decision cycle — no torn reads.
        """
        import time as _time
        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 D1 (same rule as the property).
            return False
        snap = getattr(self, "_blind_hold_snapshot", None)
        if snap is not None:
            value, at = snap
            if (_time.monotonic() - at) <= float(max_age_s):
                return bool(value)
        return bool(self.blind_hold_active)

    def reserve_write_verifiable(self) -> bool:
        """True iff the reserve write path is proveably verifiable now.

        Thin delegate over `WriteVerifier.is_reserve_verifiable()`. See
        docstring there for status vocabulary.
        """
        wv = getattr(self, "_write_verifier", None)
        if wv is None:
            # No verifier wired = we cannot prove writes took; treat as
            # unverifiable (fail-safe: guard errs on the side of holding).
            return False
        try:
            return bool(wv.is_reserve_verifiable())
        except Exception:  # noqa: BLE001
            return False

    def solar_production_w_envelope(
        self,
    ) -> "tuple[float, float, str, float] | None":
        """Passthrough to BatteryStrategy.solar_production_w_envelope.

        LKG wave 1 D2: threads the operator's configured array nameplate
        (config-flow field ``CONF_ENERGY_SOLAR_NAMEPLATE_W``, rung 2)
        into the envelope factory. Consumers (excess-solar path in
        `energy_pool.determine_excess_solar_actions`) call this rather
        than the battery method directly so the config-flow value is
        applied uniformly.
        """
        try:
            from .energy_const import (
                CONF_ENERGY_SOLAR_NAMEPLATE_W,
                DEFAULT_ENERGY_SOLAR_NAMEPLATE_W,
            )
            nameplate = None
            try:
                cfg = self._entity_config or {}
                raw = cfg.get(CONF_ENERGY_SOLAR_NAMEPLATE_W)
                if raw is not None:
                    nameplate = float(raw)
            except Exception:  # noqa: BLE001
                nameplate = None
            if nameplate is None or nameplate <= 0:
                nameplate = float(DEFAULT_ENERGY_SOLAR_NAMEPLATE_W)
            return self._battery.solar_production_w_envelope(
                nameplate_w=nameplate,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "solar_production_w_envelope passthrough failed (swallowed)",
                exc_info=True,
            )
            return None

    def soc_envelope(self) -> tuple[float, float] | None:
        """Passthrough to BatteryStrategy.soc_envelope (D5)."""
        try:
            return self._battery.soc_envelope()
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------------
    # Fix-up D-HIGH-2 + D-MED-2 (Batch 4) — liveness-release helper.
    # ------------------------------------------------------------------
    # Single choke-point for the TWO sanctioned INV-BW1 escape hatches:
    #   * max-defer expiry (guard has held past `CONF_BLIND_WINDOW_MAX_DEFER_MIN`).
    #   * DP must-start-by fire (INV-DP2 liveness ceiling).
    #
    # Before this helper, the two paths silently released without
    # consulting the envelope OR emitting a decision_log row — the
    # exact "silent fall-through to plain ensure-on" the RULING closed.
    # ------------------------------------------------------------------
    def blind_window_liveness_release(
        self,
        evse_id: str,
        reason: str,
        has_pressure: bool = False,
    ) -> bool:
        """Consult the envelope; permit or refuse a liveness release.

        Semantics per RULING:
          * If `has_pressure` is True (must-start-by pressure IS the
            pressure), the release is ALWAYS permitted — INV-DP2 trumps.
          * Otherwise consult `soc_envelope()`. If the envelope's LOWER
            bound is below the drain threshold AND we have no pressure,
            we PREFER holding the pause — return False so the caller
            keeps membership. If the envelope proves lower >= drain,
            release is permitted. If the envelope is unknown, release
            is permitted at max-defer expiry — the whole point of the
            max-defer bound is to yield after the cap.

        Whether the helper returns True (release) or False (hold pause),
        a `decision_log` row is scheduled (`decision_type=
        'blind_window_liveness_release'`) so no path silently emits a
        turn_on OR silently holds.

        Sync-callable (both call sites are inside sync decision-cycle
        loops). The DB write is scheduled via `hass.async_create_task`.
        """
        # 1) Snapshot envelope + drain target for both the decision AND
        #    the persisted row.
        try:
            env = self.soc_envelope()
        except Exception:  # noqa: BLE001
            env = None
        # EC-SOC-LADDER-XVALIDATE-1 D2: route through the safe accessor
        # so a live Number inversion cannot push the drain target below
        # reserve_soc for the blind-window liveness-release decision.
        drain_target = None
        try:
            _v = self.safely_ordered_ladder().get("ev_battery_drain_soc")
            if _v is None:
                _v = getattr(self, "_ev_battery_drain_soc", None)
            drain_target = int(_v or 0) or None
        except Exception:  # noqa: BLE001
            drain_target = None

        env_lower = env[0] if env else None
        env_upper = env[1] if env else None
        # Batch-4 note (documented per Batch-5 (7)): when `drain_target`
        # is None (operator has NOT wired `_ev_battery_drain_soc`), the
        # AND-clause below evaluates False — envelope_low_below_drain=False
        # — and (under has_pressure=False) the release will be permitted.
        # RATIONALE: no wired drain target ⇒ no numeric safety floor
        # exists ⇒ the guard has no basis to hold pause on envelope
        # grounds. The alternative (default drain=X) would inject a
        # fabricated policy number, which the "Numbers Get Knobs"
        # ladder in CLAUDE.md explicitly bars. Operators wanting a
        # protective floor MUST wire the drain-target knob; otherwise
        # max-defer expiry yields cleanly. This matches the current
        # semantics of `_blind_window_envelope_permits_ride` where a
        # None drain_target also returns False (no proof possible).
        envelope_low_below_drain = (
            env_lower is not None
            and drain_target is not None
            and env_lower < float(drain_target)
        )

        # 2) Decide.
        if has_pressure:
            release = True
            decision_note = "must_start_by_pressure_overrides_envelope"
        elif envelope_low_below_drain:
            release = False
            decision_note = "envelope_low_below_drain_and_no_pressure"
        else:
            # Envelope unknown OR envelope proves safe → release.
            release = True
            decision_note = (
                "envelope_permits_release" if env_lower is not None
                else "envelope_unknown_max_defer_yield"
            )

        # 3) Schedule the durable decision_log row (never blocks).
        # Fix-up D-LOW-3 (Batch 6) — EPOCH DEDUP on liveness-release rows.
        # Dedup key = (evse_id, epoch_iso, branch). BOTH branches (release
        # vs refusal) are separately deduped so a legitimate branch flip
        # (e.g. envelope proves safe after several refusals, then release)
        # still gets its own single row per epoch. The earlier code
        # scheduled one row per consultation, which under a busy blind
        # window could emit many rows per (evse, epoch) — Bug Class #34
        # noise contour on decision_log for a hot rare-fire path.
        try:
            epoch = getattr(self._ev, "_blind_window_epoch_started_at", None)
        except Exception:  # noqa: BLE001
            epoch = None
        epoch_key = epoch.isoformat() if epoch is not None else ""
        branch = "release" if release else "refuse"
        dedup_key = (evse_id, epoch_key, branch)
        seen = getattr(self, "_blind_window_liveness_release_logged", None)
        if seen is None:
            seen = set()
            self._blind_window_liveness_release_logged = seen
        if dedup_key in seen:
            _LOGGER.debug(
                "liveness_release: row suppressed (already logged this "
                "epoch: evse=%s branch=%s)",
                evse_id, branch,
            )
        else:
            seen.add(dedup_key)
            try:
                self.hass.async_create_task(
                    self._log_blind_window_liveness_release(
                        evse_id=evse_id,
                        reason=reason,
                        release=release,
                        has_pressure=has_pressure,
                        env_lower=env_lower,
                        env_upper=env_upper,
                        drain_target=drain_target,
                        decision_note=decision_note,
                    ),
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "liveness_release: schedule log failed (swallowed)",
                    exc_info=True,
                )
        _LOGGER.info(
            "blind-window liveness release: evse=%s reason=%s release=%s "
            "note=%s env=%s drain_target=%s pressure=%s",
            evse_id, reason, release, decision_note,
            (env_lower, env_upper) if env else None,
            drain_target, has_pressure,
        )
        return release

    async def _log_blind_window_liveness_release(
        self,
        evse_id: str,
        reason: str,
        release: bool,
        has_pressure: bool,
        env_lower: float | None,
        env_upper: float | None,
        drain_target: int | None,
        decision_note: str,
    ) -> None:
        """Write one decision_log row per liveness-release consultation."""
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            import json as _json
            context = {
                "evse_id": evse_id,
                "reason": reason,
                "has_pressure": bool(has_pressure),
                "envelope_lower": env_lower,
                "envelope_upper": env_upper,
                "drain_target_soc": drain_target,
                "decision_note": decision_note,
            }
            action = {"released": bool(release)}
            await db.log_coordinator_decision(
                coordinator_id="energy",
                decision_type="blind_window_liveness_release",
                context_json=_json.dumps(context),
                action_json=_json.dumps(action),
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "_log_blind_window_liveness_release raised (swallowed)",
                exc_info=True,
            )

    # ------------------------------------------------------------------
    # Fix-up B5 (Batch 4) — INV-BW1 defer decision_log rows.
    # ------------------------------------------------------------------
    # ONE row per (evse_id, epoch) — dedup keyed on the epoch's ISO
    # timestamp so a multi-hour outage generates a bounded set of rows
    # (max = #EVSEs). Same dedup applies to
    # `_blind_window_defers_this_epoch` — the observability counter is
    # now "distinct EVSEs deferred this epoch", not "ticks the guard
    # held" (which grew unboundedly with tick cadence).
    # ------------------------------------------------------------------
    def maybe_log_blind_window_defer(self, evse_id: str) -> bool:
        """Return True iff this (evse_id, epoch) is the FIRST defer this
        epoch — caller uses the return value to gate the counter
        increment so it stays deduped.

        Idempotent within an epoch: subsequent calls return False and
        do not schedule a duplicate row.

        Called by `EVChargerController.determine_actions` / `determine_
        excess_solar_actions` at each fail-safe defer site.
        """
        try:
            epoch = getattr(self._ev, "_blind_window_epoch_started_at", None)
        except Exception:  # noqa: BLE001
            epoch = None
        epoch_key = epoch.isoformat() if epoch is not None else ""
        key = (evse_id, epoch_key)
        seen = getattr(self, "_blind_window_defer_logged", None)
        if seen is None:
            seen = set()
            self._blind_window_defer_logged = seen
        if key in seen:
            return False
        seen.add(key)
        try:
            self.hass.async_create_task(
                self._log_blind_window_defer(evse_id=evse_id, epoch_key=epoch_key),
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "maybe_log_blind_window_defer: schedule failed (swallowed)",
                exc_info=True,
            )
        return True

    def _reset_blind_window_defer_dedup(self) -> None:
        """Called from the guard's clear-path (raw predicate False) so a
        new epoch starts with a fresh dedup set.
        """
        self._blind_window_defer_logged = set()
        # Fix-up D-LOW-3 (Batch 6) — also clear the liveness-release
        # dedup so the next epoch's release/refuse decisions get their
        # own rows (no cross-epoch dedup leakage).
        self._blind_window_liveness_release_logged = set()

    async def _log_blind_window_defer(
        self, evse_id: str, epoch_key: str,
    ) -> None:
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            import json as _json
            # Snapshot envelope + verifier state for forensic completeness.
            env = self.soc_envelope()
            context = {
                "evse_id": evse_id,
                "epoch": epoch_key,
                "reserve_verifiable": bool(self.reserve_write_verifiable()),
                "blind_hold_active": bool(self.blind_hold_active),
                "envelope_lower": env[0] if env else None,
                "envelope_upper": env[1] if env else None,
            }
            action = {"deferred": True}
            await db.log_coordinator_decision(
                coordinator_id="energy",
                decision_type="blind_window_defer",
                context_json=_json.dumps(context),
                action_json=_json.dumps(action),
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "_log_blind_window_defer raised (swallowed)", exc_info=True,
            )

    async def _log_dp_eval_decision(
        self,
        prev_state: Any,
        now: Any,
        inputs: Any,
        period: str,
        ev_load_w: float | None,
    ) -> None:
        """D2: persist one dp_eval row to decision_log per DP tick.

        REUSES `Database.log_coordinator_decision` (database.py:2047).
        Context shape matches the plan D2 spec so a future forensic query
        can reconstruct the eval that led (or did not lead) to a transition.
        """
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            import json as _json
            # Live SOC + LKG envelope for forensic completeness — during a
            # blind window `soc` will be None; the envelope may still bound it.
            env = None
            try:
                env = self._battery.soc_envelope()
            except Exception:  # noqa: BLE001
                env = None
            reserve_verifiable = self.reserve_write_verifiable()
            # DP-REASON-NULL-1: the DrainPrecedenceState carrier has no
            # `reason` attribute — the true eval reason lives on the
            # last_eval_snapshot["decision"]["reason"] blob written by
            # _snapshot_eval in energy_drain_precedence.py. Pre-eval
            # ticks (empty snapshot) still write safely as None.
            _dp_reason = None
            try:
                _snap = getattr(self._dp_carrier, "last_eval_snapshot", None) or {}
                _dec = _snap.get("decision") if isinstance(_snap, dict) else None
                if isinstance(_dec, dict):
                    _dp_reason = _dec.get("reason")
            except Exception:  # noqa: BLE001
                _dp_reason = None
            context = {
                "state": str(getattr(self._dp_carrier, "state", None)),
                "prior_state": str(prev_state),
                "reason": _dp_reason,
                "charger_rate_kw": float(getattr(inputs, "charger_rate_kw", 0.0) or 0.0),
                "soc": getattr(inputs, "soc", None),
                "is_blind_hold": bool(getattr(inputs, "is_blind_hold", False)),
                "reserve_verifiable": bool(reserve_verifiable),
                "target_soc": None,
                "drain_target_soc": int(getattr(inputs, "drain_target_soc", 0) or 0),
                "tou_period": period,
                "force_charge_active": bool(getattr(inputs, "force_charge_active", False)),
                "soc_envelope_lower": env[0] if env else None,
                "soc_envelope_upper": env[1] if env else None,
                "ev_load_w": float(ev_load_w or 0.0),
                "now_iso": now.isoformat() if now is not None else None,
            }
            action = {
                "transitioned": (
                    str(prev_state) != str(getattr(self._dp_carrier, "state", None))
                ),
                "next_state": str(getattr(self._dp_carrier, "state", None)),
            }
            await db.log_coordinator_decision(
                coordinator_id="energy",
                decision_type="dp_eval",
                context_json=_json.dumps(context),
                action_json=_json.dumps(action),
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("_log_dp_eval_decision raised (swallowed)", exc_info=True)

    def mains_export_active(self, threshold_w: float = 100.0) -> bool | None:
        """D4: excess-solar backup path via optional Emporia mains sensor.

        Returns True/False when the operator has wired
        `CONF_ENERGY_MAINS_EXPORT_ENTITY` and its state is a positive
        export power > threshold_w. Returns None when unwired (caller
        falls back to current Envoy-only behavior).

        `threshold_w` — WATTS. Documented on `CONF_ENERGY_MAINS_EXPORT_ENTITY`
        as W-only; the entity's raw numeric state is normalized here
        (Fix-up A-MED-1, Batch 3). Bug Class #30 (unit normalization):
        Emporia typically reports W; some setups expose the same signal
        via a `sensor.*_kw` template that reads kW. We honor the
        entity's `unit_of_measurement`:
          * "W"  / None / "" → treat state as W (identity).
          * "kW" / "kw"      → multiply by 1000.
          * anything else    → refuse to compare (return None); a
            wiring/units bug must not silently pass the guard.
        """
        from .energy_const import CONF_ENERGY_MAINS_EXPORT_ENTITY
        try:
            eid = (self._entity_config or {}).get(
                CONF_ENERGY_MAINS_EXPORT_ENTITY
            )
        except Exception:  # noqa: BLE001
            eid = None
        if not eid:
            return None
        try:
            st = self.hass.states.get(eid)
            if st is None or st.state in ("unknown", "unavailable"):
                return None
            v = float(st.state)
        except (ValueError, TypeError, AttributeError):
            return None
        # A-MED-1 (Batch 3) — honor unit_of_measurement per Bug Class #30.
        try:
            uom = st.attributes.get("unit_of_measurement", "")
        except Exception:  # noqa: BLE001
            uom = ""
        uom_norm = (uom or "").strip()
        if uom_norm in ("kW", "kw"):
            v *= 1000.0
        elif uom_norm not in ("W", "w", "", None):
            # Unknown unit — refuse to admit as W-comparable. Better to
            # return None (caller falls through to fail-safe) than to
            # silently compare mixed units and admit a wiring bug.
            _LOGGER.debug(
                "mains_export_active: %s has unexpected unit=%r; "
                "refusing to compare (fail-safe None)",
                eid, uom,
            )
            return None
        return v > float(threshold_w)

    def _dp_needed_kwh_plugged(self) -> float:
        """Sum needed_kwh only over currently-plugged-in EVSEs.

        B2c-2 fix-up (item 1 — MEDIUM): the pre-fix `needed_kwh` summed
        BOTH per-EVSE knobs unconditionally, so a ~100 kWh worst-case
        total made the transition's `fits before must-start-by` check
        nearly never true when only one car was plugged in.

        Membership predicate mirrors the transition-entry scan at
        `_dp_decision_tick` (charging=True) plus the DP-owned paused set
        (`_paused_by_dp`), so a car that has just been paused by an
        earlier tick still contributes its needed_kwh until the state
        machine leaves TRANSITIONED. Cars not plugged in contribute 0.

        B2c-3 M-1 (accepted gap): a plugged car that is idle under car-
        side scheduling (not drawing power AND not DP-paused) contributes
        0 kWh here and can auto-start mid-window. `_get_evse_state`
        (energy_pool.py:293) exposes only `is_on`, `power`, `status`,
        `charging`, `power_source` — none of which is a reliable
        plugged/connected signal across the EVSE integrations we
        support (Emporia W, Tesla Wall Connector, Wallbox; the `status`
        attribute string is manufacturer-specific and not verified).
        Widening the predicate on an invented / unverified attribute
        would risk `_dp_get_state`-style shape drift; INV-DP2 liveness
        (must_start_by fire) is the accepted backstop for this shape,
        forcing the car ON at the deadline regardless of the missed
        contribution here.
        """
        # Fixed keying today: two named knobs matching the well-known
        # EVSE ids in DEFAULT_EVSE_ENTITIES (energy_pool.py:163-176).
        _per_id = {
            "garage_a": float(getattr(self, "_dp_needed_kwh_garage_a", 0.0)),
            "garage_b": float(getattr(self, "_dp_needed_kwh_garage_b", 0.0)),
        }
        total = 0.0
        for evse_id in self._ev._evse:  # noqa: SLF001
            need = _per_id.get(evse_id)
            if not need:
                continue
            try:
                plugged = (
                    evse_id in self._ev._paused_by_dp  # noqa: SLF001
                    or self._ev._get_evse_state(evse_id).get(  # noqa: SLF001
                        "charging", False,
                    )
                )
            except Exception:  # noqa: BLE001
                plugged = False
            if plugged:
                total += need
        return total

    def _dp_house_load_kw(self, ev_load_w: float | None) -> float:
        """Resolve live house-load (kW) for the drain-precedence tick.

        B2c-1 fix-up (item 2 — CRITICAL, was 0.0 stub).

        Two independent readings, honoring
        `CONF_DP_HOUSE_LOAD_SOURCE` selector values:
            * "live_span" — SPAN mains (r1 + r2) in W, minus EVSE draw.
            * "r1_base"   — R1 fitted-model daily prediction / 24h.
            * "max_span_r1" (default) — max of the two.

        Both readings are None-safe (missing / stale entity returns None).
        If BOTH are unavailable, returns 0.0 — the caller feeds this into
        `TransitionInputs.house_load_kw`, and `_dp_maybe_tick` treats a
        non-positive value as MISSING_INPUTS → abstain (no state change).
        """
        # (a) Live SPAN mains — sum r1 + r2 (W), subtract EVSE draw.
        # EC-HOUSE-ENTITY-DEFAULTS-1 fix-up: the two mains readings are
        # role-keyed options (pinned on this house); unset = reading absent.
        from .energy_const import (
            CONF_ENERGY_DP_SPAN_R1_ENTITY,
            CONF_ENERGY_DP_SPAN_R2_ENTITY,
        )
        _cfg = getattr(self, "_entity_config", None) or {}
        _r1_eid = _cfg.get(CONF_ENERGY_DP_SPAN_R1_ENTITY)
        _r2_eid = _cfg.get(CONF_ENERGY_DP_SPAN_R2_ENTITY)
        span_r1 = self._get_state_float(_r1_eid) if _r1_eid else None
        span_r2 = self._get_state_float(_r2_eid) if _r2_eid else None
        live_kw: float | None = None
        if span_r1 is not None or span_r2 is not None:
            total_w = (span_r1 or 0.0) + (span_r2 or 0.0)
            total_w -= float(ev_load_w or 0.0)
            live_kw = max(0.0, total_w / 1000.0)

        # (b) R1 fitted-model base: predicted daily consumption / 24h.
        base_kw: float | None = None
        try:
            forecast = self._predictor._get_current_prediction()  # noqa: SLF001
            pc = forecast.get("predicted_consumption_kwh")
            if pc is not None:
                base_kw = float(pc) / 24.0
        except Exception:  # noqa: BLE001
            base_kw = None

        src = getattr(self, "_dp_house_load_source", "max_span_r1")
        if src == "live_span":
            return float(live_kw) if live_kw is not None else 0.0
        if src == "r1_base":
            return float(base_kw) if base_kw is not None else 0.0
        # "max_span_r1" default
        candidates = [v for v in (live_kw, base_kw) if v is not None]
        return float(max(candidates)) if candidates else 0.0

    def _run_dp_shadow_eval(
        self,
        *,
        decision: dict[str, Any],
        ev_load_w: float | None,
        period: str,
        drain_target_soc: int | None,
    ) -> None:
        """v5.21.0 D4 — Shadow eval (kill switch OFF path).

        Runs the SAME `evaluate_dp_transition` pure function used by the
        enabled path, but publishes its verdict ONLY as `shadow_*` attrs
        on the DP carrier — NO state mutation, NO reserve write, NO EVSE
        pause, NO `_paused_by_dp` addition, NO KV persist, NO ledger
        stamp. INV-BAEC-SHADOW guarantees the caller-side gate (before the
        `_DPSkip` raise) is the single point that prevents actuation.

        Publishes:
            shadow_decision   ∈ {would_transition, would_hold, not_applicable}
            shadow_reason     — reason code from the pure eval
            shadow_last_eval_at
            shadow_last_eval_snapshot  — {inputs: ..., decision: ...}

        Not-applicable is emitted when the eval CANNOT sensibly run this
        tick (blind_hold, no charging EVSE, outside night window).
        Would-hold when the arithmetic says "does not fit". Would-transition
        when it fits.
        """
        from homeassistant.util import dt as dt_util  # local for tests
        from .energy_drain_precedence import (
            evaluate_dp_transition as _dp_evaluate,
            TransitionInputs as _DPInputs,
            compute_must_start_by as _dp_compute_must_start_by,
            DP_REASON_BLIND_HOLD,
            DP_REASON_NO_CHARGING_EVSE,
            DP_REASON_MISSING_SOC,
            DP_REASON_MISSING_INPUTS,
            DP_REASON_FORCE_CHARGE_ACTIVE,
        )
        from .energy_const import DP_SHADOW_LOG_RATE_LIMIT_S

        now = dt_util.now()

        # Outside off_peak window → nothing sensible to shadow.
        if period != "off_peak":
            self._dp_carrier.shadow_decision = "not_applicable"
            self._dp_carrier.shadow_reason = "outside_night_window"
            self._dp_carrier.shadow_last_eval_at = now
            self._dp_carrier.shadow_last_eval_snapshot = {}
            return

        # C-HIGH-1 precedence: compute the blind signal FIRST so a
        # blind-hold tick reports its safety reason ("blind_hold") even
        # when drain_target_soc is also None. Blind is the load-bearing
        # safety signal; drain-None is a downstream input problem.
        _soc = decision.get("soc")
        try:
            _env_ok_sh = bool(self._battery.envoy_available)
        except Exception:  # noqa: BLE001
            _env_ok_sh = True
        try:
            _bat_soc_sh = self._battery.battery_soc
        except Exception:  # noqa: BLE001
            _bat_soc_sh = None
        # Textually distinct from the DP tick's identical expression so the
        # C-mutation anchor at test_MUTATION_item3_blind_signal remains
        # uniquely bound to the DP tick site (the load-bearing one for
        # actuation).
        _shadow_blind = bool((not _env_ok_sh) and _bat_soc_sh is None)
        if _shadow_blind:
            self._dp_carrier.shadow_decision = "not_applicable"
            self._dp_carrier.shadow_reason = DP_REASON_BLIND_HOLD
            self._dp_carrier.shadow_last_eval_at = now
            self._dp_carrier.shadow_last_eval_snapshot = {}
            return

        # dp-drain-target-value-stamp — no THIS-tick composed drain target
        # (determine_mode did not reach the off_peak drain-fallback branch,
        # e.g. full_hold, arbitrage CHARGE, or non-off_peak). TransitionInputs
        # requires an int, so shadow is not applicable this tick.
        if drain_target_soc is None:
            self._dp_carrier.shadow_decision = "not_applicable"
            self._dp_carrier.shadow_reason = "no_drain_target_this_tick"
            self._dp_carrier.shadow_last_eval_at = now
            self._dp_carrier.shadow_last_eval_snapshot = {}
            return

        inputs = _DPInputs(
            # Bypass the in-eval kill-switch branch — the OUTER gate is the
            # authority. The shadow's whole point is to answer "what would
            # the enabled path decide right now?".
            dp_enabled=True,
            is_blind_hold=_shadow_blind,
            force_charge_active=(
                self._ev._force_charge_until is not None  # noqa: SLF001
                and self._ev._force_charge_until > now  # noqa: SLF001
            ),
            soc=int(_soc) if _soc is not None else None,
            # dp-drain-target-value-stamp — R2 shadow site (:4271).
            # Consume THIS tick's composed off_peak drain floor verbatim,
            # NOT the static `_ev_battery_drain_soc` R1 knob.
            drain_target_soc=int(drain_target_soc),
            any_evse_charging=self._is_any_evse_charging(),
            charger_rate_kw=float((ev_load_w or 0.0) / 1000.0),
            needed_kwh=self._dp_needed_kwh_plugged(),
            house_load_kw=self._dp_house_load_kw(ev_load_w),
            now=now,
            must_start_by_dt=_dp_compute_must_start_by(
                now,
                minutes_past_midnight=self._dp_must_start_by_min,
            ),
            margin_min=int(self._dp_margin_min),
            eval_delay_min=int(self._dp_eval_delay_min),
        )

        dec = _dp_evaluate(inputs)

        # Reason → shadow_decision categorization.
        _na_reasons = {
            DP_REASON_BLIND_HOLD,
            DP_REASON_NO_CHARGING_EVSE,
            DP_REASON_MISSING_SOC,
            DP_REASON_MISSING_INPUTS,
            DP_REASON_FORCE_CHARGE_ACTIVE,
        }
        if dec.reason in _na_reasons:
            verdict = "not_applicable"
        elif dec.transition:
            verdict = "would_transition"
        else:
            verdict = "would_hold"

        # Publish attrs (in-memory only; sensor picks them up via to_attrs).
        self._dp_carrier.shadow_decision = verdict
        self._dp_carrier.shadow_reason = dec.reason
        self._dp_carrier.shadow_last_eval_at = now
        self._dp_carrier.shadow_last_eval_snapshot = {
            "inputs": inputs.to_snapshot(),
            "decision": dec.to_snapshot(),
        }

        # Rate-limited INFO log (5-min default; log-volume safety bound).
        last_log = getattr(self, "_dp_last_shadow_log_at", None)
        should_log = (
            last_log is None
            or (now - last_log).total_seconds() >= DP_SHADOW_LOG_RATE_LIMIT_S
        )
        if should_log:
            _LOGGER.info(
                "BAEC shadow eval: verdict=%s reason=%s soc=%s "
                "drain_target=%s charging=%s",
                verdict, dec.reason, inputs.soc,
                inputs.drain_target_soc, inputs.any_evse_charging,
            )
            self._dp_last_shadow_log_at = now

    def _dp_decision_tick(
        self, decision: dict[str, Any], period: str, ev_load_w: float | None,
        *, drain_target_soc: int | None,
        ev_start_hold: str | None = None,
    ) -> None:
        """Drain-precedence per-cycle tick body (B2c-1 fix-up extraction).

        Review D D-HIGH-1: ``ev_start_hold`` is the tick-start EV-start
        gate (`_ev_start_hold_label`, captured in the decision cycle);
        threaded verbatim into EVERY `_apply_dp_reversion` call below so no
        DP release turns an EVSE on in a tick whose decision (or switch /
        ledger) has grid charging on.

        Moved out of `_decision_cycle_impl` so tests can drive the exact
        block bytes end-to-end. Callers wrap this in `try/except _DPSkip`
        (night-gate short-circuit) + generic `except Exception` (defensive
        swallow).

        Fix-up items landed here:
            1. CRITICAL — paused-aware exit predicate (was `not
               _is_any_evse_charging` → flapped false the same tick DP
               dispatched turn_off).
            2. CRITICAL — live `house_load_kw` (was 0.0 stub).
            3. HIGH     — real fully-blind signal (was invented attr).
            4. HIGH     — second plug-in re-scan (car B claimed +1 tick).
            5. HIGH     — kill-switch hoist BEFORE night gate (mid-window
               flip-off releases pause + reverts carrier same-tick,
               daytime or not).
            6. HIGH     — night-window gate (off_peak only) via
               `_tou.get_current_period()` — never hardcode hours.
        """
        from homeassistant.util import dt as dt_util  # local for tests
        from .energy_drain_precedence import (
            is_dp_enabled as _dp_is_enabled,
            _dp_maybe_tick as _dp_tick,
            TransitionInputs as _DPInputs,
            compute_must_start_by as _dp_compute_must_start_by,
            DPState as _DPState,
        )

        # ---- item 5: kill-switch hoist (runs unconditionally FIRST) ----
        _dp_on = _dp_is_enabled(self)
        if not _dp_on:
            _has_dp_state = (
                bool(self._ev._paused_by_dp)  # noqa: SLF001
                or self._dp_decision_soc is not None
                or self._dp_carrier.state != _DPState.HOLD_ONLY
            )
            if _has_dp_state:
                self._apply_dp_reversion(
                    tou_period=period, ev_start_hold=ev_start_hold,
                )
                _unsub = getattr(self, "_dp_must_start_unsub", None)
                if _unsub is not None:
                    try:
                        _unsub()
                    except Exception:  # noqa: BLE001
                        pass
                    self._dp_must_start_unsub = None
                self._dp_carrier.state = _DPState.HOLD_ONLY
                self.hass.async_create_task(self._save_evse_state())

        # ---- B2c-3 H-2: sticky retry driver (HOLD_ONLY orphan) ----
        # After H-2 made `_apply_dp_reversion` sticky on peer/TOU
        # deferral, we need a driver that re-fires reversion each cycle
        # until the set drains. The kill-switch hoist above covers the
        # switch-OFF path; this covers switch-ON restart-orphan cleanup
        # (H-1 restore path leaves a non-empty `_paused_by_dp` with a
        # HOLD_ONLY carrier from `restore_from_blob`'s coercion) AND
        # the normal TRANSITIONED→HOLD_ONLY retry when the initial
        # reversion deferred. Runs BEFORE the night-window gate: the
        # TOU-defer inside reversion will keep sticky during peak,
        # and off_peak returns will drain cleanly. Gate on `_dp_on`
        # so a disabled switch doesn't compete with the hoist above
        # (the hoist already handled it via _has_dp_state).
        if (
            _dp_on
            and self._dp_carrier.state == _DPState.HOLD_ONLY
            and self._ev._paused_by_dp  # noqa: SLF001
        ):
            self._apply_dp_reversion(
                tou_period=period, ev_start_hold=ev_start_hold,
            )

        # v5.21.0 D4 — SHADOW-EVAL side-effect-free eval on the OFF-side of
        # the night-window gate. INV-BAEC-SHADOW: publish observability
        # attrs + rate-limited INFO log, then FALL THROUGH into the
        # existing `_DPSkip` raise. The gate below IS the single caller-
        # side early-return C's mutation anchor neuters — remove the
        # `raise _DPSkip()` and actuation resumes on the switch-OFF side.
        # v5.21.0 fix-up (B-LOW-1): gate solely on `not _dp_on` so the
        # switch-ON daytime path does NOT publish `not_applicable` churn
        # every tick. The helper's internal gates handle the off_peak /
        # blind_hold / no-charging cases when the switch IS off.
        if not _dp_on:
            try:
                self._run_dp_shadow_eval(
                    decision=decision, ev_load_w=ev_load_w, period=period,
                    drain_target_soc=drain_target_soc,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("DP shadow eval raised", exc_info=True)
        # ---- item 6: night-window gate ----
        if not _dp_on or self._tou.get_current_period() != "off_peak":
            raise _DPSkip()

        # dp-drain-target-value-stamp — INV-DP-DRAIN-1e with 5c debounce.
        # No composed drain target from THIS tick's determine_mode
        # (drain-fallback branch not entered, e.g. full_hold / arbitrage
        # CHARGE). Debounce (2 consecutive None-while-TRANSITIONED ticks)
        # then release, using the same reversion contract as the peer
        # paused-aware-exit site (~:4614-4621):
        # try_transition(HOLD_ONLY) → _apply_dp_reversion → persist.
        # must-start-by remains an independent backstop (its point-in-time
        # callback fires regardless of this streak).
        if drain_target_soc is None:
            if self._dp_carrier.state == _DPState.TRANSITIONED:
                self._dp_none_streak = getattr(
                    self, "_dp_none_streak", 0,
                ) + 1
                if self._dp_none_streak >= 2:
                    _LOGGER.info(
                        "drain-precedence: forcing reversion — "
                        "determine_mode did not stamp an off_peak drain "
                        "target for %d consecutive ticks",
                        self._dp_none_streak,
                    )
                    from .energy_drain_precedence import (
                        try_transition as _dp_try_1e,
                    )
                    _dp_try_1e(
                        self._dp_carrier, _DPState.HOLD_ONLY,
                        now_provider=dt_util.now,
                    )
                    self._apply_dp_reversion(
                        tou_period=period, ev_start_hold=ev_start_hold,
                    )
                    self.hass.async_create_task(self._save_evse_state())
                    self._dp_none_streak = 0
                else:
                    _LOGGER.info(
                        "drain-precedence: 1st None-while-TRANSITIONED "
                        "tick — deferring release (debounce)",
                    )
            else:
                # Not TRANSITIONED — no pause to release; reset streak.
                self._dp_none_streak = 0
            raise _DPSkip()
        # A THIS-tick composed floor exists — any prior None streak is
        # discharged. Reset counter so a future streak starts fresh.
        self._dp_none_streak = 0

        _prev_dp_state = self._dp_carrier.state
        _now_dp = dt_util.now()
        _soc = decision.get("soc")

        # ---- item 3: real fully-blind signal ----
        try:
            _env_ok = bool(self._battery.envoy_available)
        except Exception:  # noqa: BLE001
            _env_ok = True
        try:
            _bat_soc = self._battery.battery_soc
        except Exception:  # noqa: BLE001
            _bat_soc = None

        # Fix-up B7 (Batch 5) — single per-tick truth. Compute the
        # is_blind_hold value ONCE here and thread it into (a) the
        # DPInputs shape below AND (b) the coord's snapshot slot for
        # the guard path to consult during THIS same tick.
        _tick_is_blind_hold = bool((not _env_ok) and _bat_soc is None)
        # Defensive: extracted-namespace test FakeCoords bind
        # `_dp_decision_tick` onto their own class without inheriting
        # `_record_blind_hold_snapshot`. getattr fallback keeps the
        # DP surface stable for those fixtures.
        _rec = getattr(self, "_record_blind_hold_snapshot", None)
        if callable(_rec):
            try:
                _rec(_tick_is_blind_hold)
            except Exception:  # noqa: BLE001
                pass
        _dp_inputs = _DPInputs(
            dp_enabled=True,
            is_blind_hold=_tick_is_blind_hold,  # B7
            force_charge_active=(
                self._ev._force_charge_until is not None  # noqa: SLF001
                and self._ev._force_charge_until > _now_dp  # noqa: SLF001
            ),
            soc=int(_soc) if _soc is not None else None,
            # dp-drain-target-value-stamp — R2 real-tick site (:4456).
            # Consume THIS tick's composed off_peak drain floor verbatim.
            drain_target_soc=int(drain_target_soc),
            any_evse_charging=self._is_any_evse_charging(),
            charger_rate_kw=float((ev_load_w or 0.0) / 1000.0),
            # B2c-2 item 1: per-plugged-car sum. Cars not plugged in do
            # not contribute their worst-case need to the fits check.
            needed_kwh=self._dp_needed_kwh_plugged(),
            # ---- item 2: live house-load ----
            house_load_kw=self._dp_house_load_kw(ev_load_w),
            now=_now_dp,
            must_start_by_dt=_dp_compute_must_start_by(
                _now_dp,
                minutes_past_midnight=self._dp_must_start_by_min,
            ),
            margin_min=int(self._dp_margin_min),
            eval_delay_min=int(self._dp_eval_delay_min),
        )

        def _persist_dp(_c):
            self.hass.async_create_task(self._save_evse_state())

        _dp_tick(
            self._dp_carrier, _dp_inputs,
            now_provider=dt_util.now,
            persister=_persist_dp,
        )

        # D2 (blind-window guard cycle): persist ONE decision_log row per DP
        # eval tick so the forensic trace the 2026-07-20 incident lacked is
        # durably captured. Non-blocking (async_create_task) — the DP tick
        # runs on the decision-cycle path. See PLANNING_ec_blind_window_evse_guard.md.
        # Fix-up B6-low (Batch 5) — track the dp_eval fire-and-forget task
        # handle so teardown can cancel it if in-flight. Sibling shape to
        # `WriteVerifier.cancel_all` (Bug Class #38 — orphan async_call_later
        # handles). We only need to retain the LAST scheduled task: DP eval
        # runs once per decision cycle (~5 min), and the DAO is idempotent
        # (INSERT), so an overlapping second task never occurs organically.
        try:
            _dp_eval_task = self.hass.async_create_task(
                self._log_dp_eval_decision(
                    prev_state=_prev_dp_state,
                    now=_now_dp,
                    inputs=_dp_inputs,
                    period=period,
                    ev_load_w=ev_load_w,
                )
            )
            # Retain the handle. On the next tick this will be overwritten;
            # the previous task is either done (task ref goes out of scope
            # cleanly) or still pending (asyncio keeps it alive via the
            # loop's ready queue). Teardown consults this slot.
            self._dp_eval_last_task = _dp_eval_task
        except Exception:  # noqa: BLE001
            _LOGGER.debug("dp_eval log dispatch failed (swallowed)", exc_info=True)

        # Fresh entry to TRANSITIONED: actuate + arm must-start-by timer.
        if (
            _prev_dp_state != _DPState.TRANSITIONED
            and self._dp_carrier.state == _DPState.TRANSITIONED
        ):
            _pause_ids = [
                eid for eid in self._ev._evse  # noqa: SLF001
                if self._ev._get_evse_state(eid).get("charging", False)  # noqa: SLF001
            ]

            # dp-drain-target-value-stamp — R2 fresh-actuation site (:4522).
            _dts_fresh = int(drain_target_soc)
            class _DPAct:
                transition = True
                drain_target_soc = _dts_fresh
                evse_ids_to_pause = _pause_ids
            self._apply_dp_transition(_DPAct())
            if self._dp_carrier.must_start_by_dt is not None:
                self._arm_dp_must_start_by_timer(
                    self._dp_carrier.must_start_by_dt,
                )

        # ---- item 4: second-plug-in re-scan while TRANSITIONED ----
        if self._dp_carrier.state == _DPState.TRANSITIONED:
            _fresh = [
                eid for eid in self._ev._evse  # noqa: SLF001
                if self._ev._get_evse_state(eid).get("charging", False)  # noqa: SLF001
                and eid not in self._ev._paused_by_dp  # noqa: SLF001
            ]
            if _fresh:
                # dp-drain-target-value-stamp — R2 rescan site (:4540).
                _dts_rescan = int(drain_target_soc)
                class _DPActRescan:
                    transition = True
                    drain_target_soc = _dts_rescan
                    evse_ids_to_pause = _fresh
                self._apply_dp_transition(_DPActRescan())

        # State-machine-driven revert edge (future-proof; primary paths
        # are the paused-aware exit below + must-start-by fire callback).
        if (
            _prev_dp_state == _DPState.TRANSITIONED
            and self._dp_carrier.state == _DPState.HOLD_ONLY
        ):
            self._apply_dp_reversion(
                tou_period=period, ev_start_hold=ev_start_hold,
            )

        # ---- item 1: paused-aware exit predicate ----
        _revert = False
        if self._dp_carrier.state == _DPState.TRANSITIONED:
            # dp-drain-target-value-stamp — R2 revert-predicate site
            # (:4555). Two-part guard preserves INV-DP-DRAIN-1e: the
            # drain_target_soc=None branch is handled above (force
            # reversion + _DPSkip); here we've already committed that
            # a THIS-tick composed floor exists, but the defensive None
            # check stays to keep the invariant airtight against future
            # callers.
            if (
                _soc is not None
                and drain_target_soc is not None
                and int(_soc) <= drain_target_soc
            ):
                _revert = True
        if self._dp_carrier.state == _DPState.MUST_START_FORCED:
            _revert = True
        if (
            self._dp_carrier.state == _DPState.TRANSITIONED
            and not self._ev._paused_by_dp  # noqa: SLF001
            and not self._is_any_evse_charging()
        ):
            _revert = True
        if _revert and self._dp_carrier.state == _DPState.TRANSITIONED:
            from .energy_drain_precedence import try_transition as _dp_try
            _dp_try(
                self._dp_carrier, _DPState.HOLD_ONLY,
                now_provider=dt_util.now,
            )
            self._apply_dp_reversion(
                tou_period=period, ev_start_hold=ev_start_hold,
            )
            self.hass.async_create_task(self._save_evse_state())

    def _apply_evse_battery_hold(self, decision: dict[str, Any]) -> dict[str, Any]:
        """Override battery reserve to captured SOC when EVSEs are charging.

        Uses the SOC captured at hold start to prevent ratchet-down effect
        where each cycle locks to progressively lower SOC.

        ------------------------------------------------------------------
        RESERVE COMPOSITION — single authoritative reference
        ------------------------------------------------------------------
        The reserve % emitted through the reserve action is the max() over
        every contributor below. All units are % SOC (0-100); each sign is
        a FLOOR (minimum acceptable reserve). max() preserves the strongest
        protection; no contributor may demote another.

        Contributors, in precedence order (matches Session B2b-iii
        `WriteVerifier._resolve_hold_owner` at
        energy_write_verify.py:1389-1418 and the effective-desired
        composition at :1418-1451):

          1. Strategy base + folds (`decision["actions"][*].data.value`,
             AKA `existing_val` in the update-in-place leg). Composed on
             the strategy side before this overlay runs:
               * reserve_soc knob                (energy_battery.py:4407)
               * inclement partial_hold clamp    (energy_battery.py:4451-4453)
               * inclement full_hold             (energy_battery.py:4428)
               * arbitrage / attain floor        (energy_battery.py:4439,4447)
             All folded into `reserve_floor` and emitted by
             `_result` (energy_battery.py:3562-3564).
          2. EVSE hold overlay (`hold_reserve` — captured at hold entry,
             stored in `self._evse_hold_soc`; set/cleared by the
             hold-active caller in `_result` energy.py:3546 + evaluate
             path energy.py:4498-4505). Clamped UP to
             `_last_reserve_level_desired` (or ledger fallback on boot
             HOLD-CURRENT paths) in the append leg to avoid oscillation
             under strategy holds (energy.py:3290-3309, v5.17.1 D-HIGH-2
             / v5.17.3 D-MED-1).
          3. DP-owned drain floor (`_dp_decision_soc` — energy.py:370;
             stamped by `_apply_dp_transition` :3444 when the DP state
             machine enters TRANSITIONED, cleared by `_apply_dp_reversion`
             :3515 / `_apply_dp_must_start_release` :3565). Folded into
             BOTH branches:
               * update-in-place leg   (energy.py:3224-3231, INV-DP3)
               * append leg            (energy.py:3320-3325, INV-DP3 parity)
             INV-DP3 is monotonic max() supremacy — the fit-supremacy
             invariant guarantees the transition floor cannot be demoted
             for the duration of TRANSITIONED.
          4. Stand-down gate (D2-HIGH-1). Applied AFTER the max()
             composition on the post-fold effective value. If a hard
             stand-down is pinned on that value for the reserve surface
             (`WriteVerifier.is_standdown_active_for_value` at
             energy_write_verify.py:1417-1436), the overlay emits NO
             reserve action for this tick — mirrors `_result`'s
             stand-down skip so the overlay side cannot re-break a
             pinned surface. Any change in effective desire cancels the
             gate (pinned value no longer matches) and dispatch resumes.
             Update-in-place leg: energy.py:3241-3251. Append leg:
             energy.py:3331-3337.
          5. Deadband suppression (`_result` responsibility, not this
             overlay's). `_result` deadband (energy_battery.py :3834+
             — INV-D2-DEADBAND / INV-EV-DEADBAND) suppresses dispatch
             within ±2%; the ledger-stamp at :3268-3270 / :3357-3359
             keeps the commanded ledger in sync with the effective
             post-max() value so the write-verification sweep does not
             false-alarm `write_reverted` during standing holds.

        Downstream, the write-verifier's `_effective_reserve_desired`
        (energy_write_verify.py :1418-1451) recomposes the same contributor
        set on the READ side so the pending watchdog + reversion sweep
        treat DP-elevated / hold-elevated / inclement-elevated reserves as
        the desired value, not as wedges. Any new floor added to this
        method MUST also be added to `_effective_reserve_desired` — the
        two composers must stay in lock-step (INV-DP5 mirror invariant).
        ------------------------------------------------------------------
        """
        # Use captured SOC from hold start, fall back to current SOC
        hold_reserve = self._evse_hold_soc
        if hold_reserve is None:
            soc = decision.get("soc")
            if soc is None:
                return decision
            hold_reserve = int(soc)

        # Copy decision to avoid mutating BatteryStrategy's internal state
        decision = {**decision, "actions": list(decision.get("actions", []))}
        decision["reason"] = decision["reason"] + " + EVSE hold"

        # Use the battery strategy's configured reserve entity for reliable matching
        from .energy_const import DEFAULT_RESERVE_SOC_ENTITY
        # H1 (2026-07-13): the reserve action target is emitted by
        # `_result` via role="write" (cloud-first). Match on the same leg
        # so the update-in-place branch actually finds the existing
        # action; append-new-action branch also emits to the same leg.
        reserve_entity = self._battery._get_entity(
            "reserve_soc_number", DEFAULT_RESERVE_SOC_ENTITY,
            role="write",
        )
        # EC-HOUSE-ENTITY-DEFAULTS-1 fix-up: no reserve role configured
        # (2nd install) → the overlay has nothing to write.
        if not reserve_entity:
            return decision

        # v5.19.0 fix-up 2 (Review D re-pass, D2-HIGH-1) — stand-down gate.
        # `_result` guards its normal dispatch leg via
        # `WriteVerifier.is_standdown_active_for_value` (energy_battery.py
        # :4519-4536). The overlay re-emits the reserve unconditionally
        # in BOTH branches (update-in-place + append), bypassing that
        # gate — a hard stand-down pinned on `hold_reserve` would then be
        # re-broken every tick from the overlay side. Read the verifier
        # None-safe (boot/tests may have wv=None) and, when the gate is
        # active on the exact hold value, emit NO reserve action from the
        # overlay for this tick. Semantics per operator directive: if the
        # effective desire or hold_reserve changes vs the pinned value,
        # the gate flips False → dispatch resumes.
        _wv_overlay = getattr(self, "_write_verifier", None)

        def _standdown_pinned_on(value: int) -> bool:
            """None-safe check: True iff hard stand-down is pinned on
            `value` for the reserve surface. Boot/tests may have
            verifier=None → returns False (gate off).
            """
            if _wv_overlay is None:
                return False
            try:
                from .energy_write_verify import (  # noqa: PLC0415
                    WRITE_VERIFY_SURFACE_RESERVE,
                )
                return bool(_wv_overlay.is_standdown_active_for_value(
                    WRITE_VERIFY_SURFACE_RESERVE, int(value),
                ))
            except Exception:  # noqa: BLE001
                return False

        def _overlay_should_send(value: int) -> bool:
            """EC-EVSE-HOLD-RESERVE-RESEND-1 send/skip gate, shared by the
            update-in-place (E3) and append (E4) legs. Reuses the strategy's
            `_reserve_reference_decision` (rules C/T/L/G) called FRESH on the
            composed hold value. The returned emit value is ignored — the
            overlay always emits `value` and never nudges, so the strategy's
            nudge clock is saved/restored around the call. Fails open (send)
            on an absent/raising/malformed decision. The first overlay tick
            after boot always sends; an optional heartbeat
            (`EVSE_HOLD_RESERVE_REFRESH_S` > 0) re-sends an unchanged hold.
            """
            send = True
            _bat = self._battery
            try:
                try:
                    _cloud = _bat._get_state_float(reserve_entity)  # noqa: SLF001
                except Exception:  # noqa: BLE001
                    _cloud = None
                _fn = getattr(_bat, "_reserve_reference_decision", None)
                if _fn is not None:
                    _missing = object()
                    _nudge_saved = getattr(_bat, "_reserve_last_nudge_at", _missing)
                    # Round 2 D2-LOW-1: the overlay never applies the nudge,
                    # so it must not record one either.
                    _pair_saved = getattr(_bat, "_reserve_last_nudge_pair", _missing)
                    try:
                        # Display-only side effect (intended): this overlay
                        # call is the tick's last writer of
                        # `_reserve_reference_source`, which the activity row
                        # reads on an overlay send.
                        _res = _fn(int(value), _cloud, _wv_overlay)
                    finally:
                        if _nudge_saved is not _missing:
                            _bat._reserve_last_nudge_at = _nudge_saved  # noqa: SLF001
                        if _pair_saved is not _missing:
                            _bat._reserve_last_nudge_pair = _pair_saved  # noqa: SLF001
                    if isinstance(_res, tuple) and len(_res) == 2:
                        send = bool(_res[0])
            except Exception:  # noqa: BLE001
                send = True
            if not getattr(self, "_evse_overlay_booted_send_done", False):
                # Observation mode skips dispatch, so do not spend the
                # one-shot there (B-LOW-1).
                if not getattr(self, "_observation_mode", False):
                    self._evse_overlay_booted_send_done = True
                return True
            if not send:
                # D-LOW-1: a reading strictly BELOW H inside the deadband
                # (e.g. hardware at H-1) is still a raise; send it, spaced
                # by rule G's same-value gap so it stays ~4/h at most.
                try:
                    from . import energy_const as _ec_lo  # noqa: PLC0415
                    from homeassistant.util import dt as _dt_lo  # noqa: PLC0415
                    _ref = None
                    if _wv_overlay is not None:
                        try:
                            _soc = _wv_overlay._read_soc_via_resolver(_bat)  # noqa: SLF001
                            _ref, _ = _wv_overlay.trusted_local_reserve(
                                _bat, int(value), _soc,
                            )
                        except Exception:  # noqa: BLE001
                            _ref = None
                    if _ref is None:
                        _ref = _cloud
                    if _ref is not None and float(_ref) < int(value):
                        _gap = float(_ec_lo.RESERVE_RESEND_MIN_GAP_S)
                        _lat = getattr(_bat, "_reserve_last_attempt_at", None)
                        _lav = getattr(_bat, "_reserve_last_attempt_value", None)
                        if (
                            _gap <= 0
                            or _lat is None
                            or _lav != int(value)
                            or (_dt_lo.utcnow() - _lat).total_seconds() >= _gap
                        ):
                            return True
                except Exception:  # noqa: BLE001
                    return True
                try:
                    from . import energy_const as _ec_ov  # noqa: PLC0415
                    _hb = float(getattr(_ec_ov, "EVSE_HOLD_RESERVE_REFRESH_S", 0))
                    if _hb > 0:
                        from homeassistant.util import dt as _dt_ov  # noqa: PLC0415
                        _at = getattr(_bat, "_reserve_last_attempt_at", None)
                        _av = getattr(_bat, "_reserve_last_attempt_value", None)
                        if (
                            _at is None
                            or _av != int(value)
                            or (_dt_ov.utcnow() - _at).total_seconds() >= _hb
                        ):
                            return True
                except Exception:  # noqa: BLE001
                    return True
            return send

        # Update existing reserve action or add new one. The EVSE hold may
        # only RAISE the reserve floor, never lower it: an existing reserve
        # action already carries the floor that the battery strategy decided
        # (e.g. an inclement partial_hold/full_hold floor, or the normal
        # reserve_soc). Capturing an EVSE-hold SOC below that floor must not
        # undercut it — max() preserves whichever protection is stronger.
        for i, action in enumerate(decision["actions"]):
            if action.get("target", "") == reserve_entity:
                existing_val = action.get("data", {}).get("value", hold_reserve)
                # Session B2b-i INV-DP3 (fit-supremacy) composition — the
                # update-in-place leg is the single reserve-write site that
                # every strategy floor already flows through:
                #   - `existing_val` carries the BatteryStrategy-composed
                #     inclement_partial_hold + arbitrage/attain floor
                #     (energy_battery.py:4407,4428,4439,4447 all write via
                #     `decision.reserve_floor`; `reserve_floor` itself is
                #     the max of reserve_soc + inclement partial_hold clamp
                #     at energy_battery.py:4451-4453).
                #   - `hold_reserve` is the EVSE-hold captured SOC
                #     (energy.py:299 `_evse_hold_soc`, appended by the
                #     hold-active caller in `_result` at energy.py:3546).
                #   - `_dp_decision_soc` is the DP-owned drain-target %
                #     stamped by `_apply_dp_transition` (energy.py init
                #     ~line 363) when the drain-precedence state machine
                #     enters TRANSITIONED and requires the reserve floor to
                #     include the drain target (INV-DP3 — the composition
                #     must be monotonic max(), never demote).
                # Each contributor is a % SOC (0-100); sign = floor
                # (minimum reserve level). max() preserves the strongest
                # protection across all four sources.
                _dp_soc = getattr(self, "_dp_decision_soc", None)
                try:
                    if _dp_soc is not None:
                        effective = max(
                            int(existing_val),
                            int(hold_reserve),
                            int(_dp_soc),
                        )
                    else:
                        effective = max(int(existing_val), int(hold_reserve))
                except (TypeError, ValueError):
                    effective = hold_reserve
                # D2-HIGH-1 gate: if stand-down is pinned on the
                # effective value being emitted, drop the reserve action
                # from this overlay tick (mirrors `_result` stand-down
                # skip). If effective differs from the pinned value,
                # the gate returns False → normal resume.
                if _standdown_pinned_on(int(effective)):
                    _LOGGER.debug(
                        "EVSE overlay: reserve action SKIPPED "
                        "(stand-down active for value=%d)",
                        int(hold_reserve),
                    )
                    decision["actions"] = [
                        a for j, a in enumerate(decision["actions"])
                        if j != i
                    ]
                    return decision
                # EC-EVSE-HOLD-RESERVE-RESEND-1 (E3): send/skip gate on the
                # composed value. Skip removes the action (the overlay's max()
                # already superseded the strategy's lower value); the ledger
                # is stamped to `effective` below either way.
                # Gate ONLY when the overlay raised the value; otherwise the
                # strategy's own action (blind release, nudge, ...) passes
                # through byte-identical.
                _raised = True
                try:
                    _raised = int(effective) != int(existing_val)
                except (TypeError, ValueError):
                    _raised = True
                if not _raised:
                    pass
                elif _overlay_should_send(int(effective)):
                    decision["actions"][i] = {
                        **action, "data": {"value": effective},
                    }
                else:
                    _LOGGER.debug(
                        "EVSE overlay: in-place reserve action SKIPPED "
                        "(value=%d already held, ref=%s)",
                        int(effective),
                        getattr(self._battery, "_reserve_reference_source", None),
                    )
                    decision["actions"] = [
                        a for j, a in enumerate(decision["actions"])
                        if j != i
                    ]
                # D2 (INV-D2-LEDGER): stamp the hold-elevated reserve
                # into the commanded ledger. `_result` (energy_battery.py
                # :3562-3564) already stamped the pre-overlay strategy
                # desired; overwrite with the effective post-max() value
                # so the write-verification sweep does NOT false-alarm
                # `write_reverted` during standing holds with deadband
                # suppressing dispatch (cloud sees `effective`, ledger
                # must too). The anchor timestamp moves only per
                # `_ledger_anchor_moves`, so a same-value stamp is a no-op.
                # reserve_level unit = % SOC (0-100), sign = floor.
                # EC-EVSE-HOLD-RESERVE-RESEND-1: when the overlay raised the
                # value, stamp on send AND skip so the ledger equals H. A
                # pass-through (not raised) is byte-identical to pre-cycle:
                # no overlay stamp.
                try:
                    if not _raised:
                        return decision
                    from homeassistant.util import dt as dt_util
                    _new = int(max(0, min(100, int(effective))))
                    # Round-2 HIGH-2: anchor rule via getattr, self-
                    # contained (this method is exec-extracted by tests);
                    # any failure degrades to `old != new`, never skips
                    # the value stamp below.
                    _old = self._battery._last_reserve_level  # noqa: SLF001
                    _am = getattr(self, "_ledger_anchor_moves", None)
                    try:
                        _mv = bool(_am(_old, _new)) if _am else _old != _new
                    except Exception:  # noqa: BLE001
                        _mv = _old != _new
                    if _mv:
                        self._battery._last_reserve_level_at = dt_util.utcnow()  # noqa: SLF001
                    self._battery._last_reserve_level = _new  # noqa: SLF001
                except (TypeError, ValueError, AttributeError):
                    pass
                return decision

        # No reserve action yet — add one using configured entity.
        # v5.17.1 fix-up (D-HIGH-2): the append path used the raw
        # `_evse_hold_soc` captured once at hold entry. Under a standing
        # strategy hold (e.g. arbitrage completed-chunk HOLD at 80) with
        # the `_result` 2% deadband suppressing the strategy's own reserve
        # action, this overlay could append `set_value(hold_soc)` — for
        # example 45 — while hardware carried 80, producing 80↔45
        # oscillation. Mirror the update-in-place `max()` semantics:
        # clamp `hold_reserve` UP to the strategy-desired reserve for this
        # tick (`_last_reserve_level_desired`, which `_result` populates
        # BEFORE the deadband decision — see energy_battery.py :3834).
        # Never lowers the EVSE hold; only raises it to preserve the
        # standing strategy protection. Also covered by the inclement-
        # floor path via the strategy floor pre-baked into desired.
        # reserve_level unit = % SOC (0-100), sign = floor (minimum).
        try:
            _desired = getattr(
                self._battery, "_last_reserve_level_desired", None,
            )
            # v5.17.3 D3 (Tier-3 D-MED-1): on boot HOLD-CURRENT paths
            # (BatteryStrategy hold-current bypass), `_last_reserve_level_desired`
            # is None because `_result` is bypassed. Without a fallback,
            # this append could set a sub-hold reserve (e.g. 45) while
            # hardware carries a strategy-restored 80 → oscillation. Fall
            # back to the commanded ledger `_last_reserve_level`, which
            # `_restore_wv_state` restores from KV at boot (energy.py:1381)
            # so the ledger IS populated even before `_result` fires.
            _ledger = getattr(
                self._battery, "_last_reserve_level", None,
            )
            _clamp_ref = _desired if _desired is not None else _ledger
            if _clamp_ref is not None:
                hold_reserve = max(int(hold_reserve), int(_clamp_ref))
        except (TypeError, ValueError, AttributeError):
            pass
        # Session B2b-ii INV-DP3 (append-leg composition parity). The
        # update-in-place leg above folds `_dp_decision_soc` into its
        # max()-composition; the no-prior-reserve-action branch must do
        # the SAME so a cycle with no strategy reserve action still emits
        # the composed DP floor. Each contributor is a % SOC (0-100),
        # sign = floor (minimum reserve level). max() preserves the
        # strongest protection. Emitted through the standard reserve
        # action leg → v5.19.0 stand-down gate (re-checked below on the
        # post-fold value) and INV-DP5 `_last_reserve_level` stamp ride
        # this path unchanged.
        _dp_soc_append = getattr(self, "_dp_decision_soc", None)
        try:
            if _dp_soc_append is not None:
                hold_reserve = max(int(hold_reserve), int(_dp_soc_append))
        except (TypeError, ValueError):
            pass
        # D2-HIGH-1 gate: skip append when stand-down pinned on the
        # POST-clamp emitted value. Ledger stamp below is likewise
        # skipped so we don't advance `_last_reserve_level_at` on a
        # no-emit tick. Re-check against the post-clamp `hold_reserve`
        # (may have been raised by the desired-clamp above).
        if _standdown_pinned_on(int(hold_reserve)):
            _LOGGER.debug(
                "EVSE overlay: reserve append SKIPPED "
                "(stand-down active for value=%d)",
                int(hold_reserve),
            )
            return decision
        # EC-EVSE-HOLD-RESERVE-RESEND-1 (E4): H computed once; send/skip gate.
        # A skip omits the append but still stamps the ledger below.
        hold_reserve = int(hold_reserve)
        if _overlay_should_send(hold_reserve):
            decision["actions"].append({
                "service": "number.set_value",
                "target": reserve_entity,
                "data": {"value": hold_reserve},
            })
        else:
            _LOGGER.debug(
                "EVSE overlay: reserve append SKIPPED "
                "(value=%d already held, ref=%s)",
                hold_reserve,
                getattr(self._battery, "_reserve_reference_source", None),
            )
        # D2 (INV-D2-LEDGER): stamp the hold-elevated reserve into the
        # commanded ledger so `current_park_floor()` sees the value the
        # hardware will actually see, not the pre-overlay strategy desired.
        # Without this, the write-verification sweep can raise a false
        # `write_reverted` when the deadband suppresses dispatch (see
        # PLANNING_energy_pause_release_hygiene.md D2). Only fires on the
        # append path — the update-in-place branch above uses `return`
        # before this point but also stamps via the dispatch tap when the
        # action actually flushes; here we cover the "no prior reserve
        # action + hold raised floor" case.
        # reserve_level unit = % SOC (0-100), sign = floor (minimum).
        try:
            from homeassistant.util import dt as dt_util
            _new = int(max(0, min(100, int(hold_reserve))))
            # Round-2 HIGH-2: self-contained anchor rule (see in-place leg).
            _old = self._battery._last_reserve_level  # noqa: SLF001
            _am = getattr(self, "_ledger_anchor_moves", None)
            try:
                _mv = bool(_am(_old, _new)) if _am else _old != _new
            except Exception:  # noqa: BLE001
                _mv = _old != _new
            if _mv:
                self._battery._last_reserve_level_at = dt_util.utcnow()  # noqa: SLF001
            self._battery._last_reserve_level = _new  # noqa: SLF001
        except (TypeError, ValueError, AttributeError):
            pass
        return decision

    def _apply_dp_transition(self, decision: Any) -> None:
        """EVSE drain-precedence actuation entry-point (Session B2b-i).

        Called by B2b-ii from the decision-cycle wiring when the DP state
        machine enters TRANSITIONED with a fitting eval and requires an
        EVSE pause + composed reserve floor write. This method does NOT
        run the state machine itself (`_dp_maybe_tick` in
        energy_drain_precedence.py owns that); it performs the SIDE
        EFFECTS the state edge implies:
            1. Claim any currently-charging EVSE into
               `EVChargerController._paused_by_dp` and dispatch
               `switch.turn_off` (via the existing `_claim_pause_dispatch_owner`
               reference-counted owner "dp") — mirrors the v5.3.9
               arbitrage-pause pattern.
            2. Stamp `_dp_decision_soc` with the drain target %; the
               update-in-place leg of `_apply_evse_battery_hold` folds
               this into the max()-composition on the NEXT decision cycle
               (INV-DP3 — never demote a floor). The write itself flows
               through `_apply_evse_battery_hold` on the standard reserve
               action leg, so v5.19.0 stand-down gate + INV-DP5
               `_desired_stamped_at` / `_last_reserve_level` stamps ride
               that path unchanged (byte-identical no-op on non-DP ticks).

        Not yet wired into the decision cycle — B2b-ii adds the call site.
        Tests invoke this method directly with a synthetic decision
        carrying `drain_target_soc` + the list of EVSE ids to pause.

        `decision`: TransitionDecision from `evaluate_dp_transition` plus
        the outer coordinator's extension attributes. Duck-typed here
        because B2b-ii will settle the exact shape. Required attrs:
            - `transition` (bool) — must be True to actuate
            - `drain_target_soc` (int %) — value stamped into `_dp_decision_soc`
            - `evse_ids_to_pause` (Iterable[str]) — pause targets
        """
        from .energy import _dp_actuation_permitted as _dp_ok
        if not _dp_ok(self):
            # WIGTON-EVSE-EVIQO-1 Table B: no battery or no rate plan → DP
            # never pauses an EVSE (and books no `_paused_by_dp` it never made).
            return
        try:
            if not getattr(decision, "transition", False):
                return
            drain_soc = int(getattr(decision, "drain_target_soc", 0) or 0)
            evse_ids = list(getattr(decision, "evse_ids_to_pause", []) or [])
        except (TypeError, ValueError):
            _LOGGER.warning(
                "drain-precedence: _apply_dp_transition rejected malformed "
                "decision %r", decision,
            )
            return

        # (1) Pause the EVSEs into `_paused_by_dp` + claim dispatch owner
        # "dp". `_ev` is the EVChargerController (energy.py:276).
        for evse_id in evse_ids:
            self._ev._paused_by_dp.add(evse_id)  # noqa: SLF001
            self._ev._claim_pause_dispatch_owner(evse_id, "dp")  # noqa: SLF001
            switch_entity = (
                self._ev._evse.get(evse_id, {}).get("switch", "")  # noqa: SLF001
            )
            if not switch_entity:
                continue
            state = self._ev._get_evse_state(evse_id)  # noqa: SLF001
            if state.get("is_on"):
                # Best-effort dispatch — B2b-ii will decide whether this
                # rides the coordinator's action queue instead. For the
                # slice we honor the pause via direct service call so
                # tests can observe the intent side-effect.
                self.hass.async_create_task(
                    self.hass.services.async_call(
                        "switch", "turn_off",
                        {"entity_id": switch_entity},
                        blocking=False,
                    )
                )
                _LOGGER.info(
                    "drain-precedence: paused EVSE %s (target=%d%%)",
                    evse_id, drain_soc,
                )

        # (2) Stamp the DP-owned decision SOC. INV-DP3 fit supremacy: the
        # next `_apply_evse_battery_hold` tick folds this into the
        # existing max() so the reserve floor cannot demote below
        # drain_target for the duration of the TRANSITIONED window.
        # Cleared by B2b-ii's reversion path when the state machine exits
        # TRANSITIONED.
        self._dp_decision_soc = drain_soc

    # ------------------------------------------------------------------
    # Session B2b-ii — reversion + must-start-by fire
    # ------------------------------------------------------------------

    def _apply_dp_reversion(
        self, tou_period: str | None = None, ev_start_hold: str | None = None,
    ) -> None:
        """Clean reversion of the DP TRANSITIONED window.

        Called by the decision-cycle wiring when `_dp_maybe_tick` drives
        the carrier from TRANSITIONED → HOLD_ONLY (charge complete OR
        floor released OR kill switch flipped). Symmetric with
        arbitrage-release in energy_pool.py:1507-1556 (see v5.15.0
        sticky release-at-floor F machinery — mirrored here):

            - STICKY deferral: on peer-owner conflict OR non-off_peak
              TOU, KEEP `_paused_by_dp` membership AND the "dp" dispatch
              claim so a later decision tick can retry. Only on
              successful dispatch (or EVSE already on) do we discard
              the id + drop the "dp" owner.
            - `_dp_decision_soc` is cleared only when the pause set is
              fully drained. INV-DP3 max()-composition thus keeps the
              floor pinned for any deferred member; when the last id
              releases, the floor collapses cleanly.
            - Cancel the must-start-by timer regardless (state machine
              has already exited TRANSITIONED — the deadline is moot).

        B2c-3 fix-up (H-2): the pre-fix loop discarded membership + drop
        the "dp" owner BEFORE the peer/TOU check, so a deferred member
        was stranded with no owner and no retry driver (kill-switch flip
        during mid_peak → car off through peak). Sticky mirrors the
        v5.15.0 pattern; retry driver lives in `_dp_decision_tick` (the
        kill-switch hoist + a new HOLD_ONLY orphan-cleanup call), keyed
        off `_has_dp_state` / `_paused_by_dp` truthiness — both of
        which stay armed while any sticky member remains.
        """
        # Cancel the must-start-by timer first so a race between clean
        # reversion and the deadline can't fire release twice.
        self._cancel_dp_must_start_by_timer()
        for evse_id in list(self._ev._paused_by_dp):  # noqa: SLF001
            # H-2 STICKY: check defer conditions BEFORE mutating
            # membership/owner. Peer-owner OR non-off_peak TOU defer
            # keeps the DP claim so the next tick retries.
            if (
                evse_id in self._ev._paused_by_arbitrage  # noqa: SLF001
                or evse_id in self._ev._paused_by_battery_drain  # noqa: SLF001
                or evse_id in self._ev._paused_by_fill_priority  # noqa: SLF001
                or evse_id in self._ev._paused_by_grid_cap  # noqa: SLF001
                or evse_id in self._ev._paused_by_load_shed  # noqa: SLF001
                or evse_id in self._ev._paused_by_us  # noqa: SLF001
                # D-HIGH-1 (Batch 2): blind-window guard peer. DP
                # reversion turn_on must NOT fire while the guard still
                # claims the EVSE — keep the DP claim sticky so a later
                # tick can retry once the outage clears.
                or evse_id in self._ev._paused_by_blind_window  # noqa: SLF001
            ):
                _LOGGER.info(
                    "drain-precedence release: %s — peer owner still holds, "
                    "keeping DP claim (sticky)",
                    evse_id,
                )
                continue
            if tou_period is not None and tou_period != "off_peak":
                _LOGGER.info(
                    "drain-precedence release: %s — TOU=%s, keeping DP claim "
                    "(sticky)",
                    evse_id, tou_period,
                )
                continue
            # Review D D-HIGH-1: the tick's EV-start gate (decision grid
            # charge / CFG switch-or-ledger ON / untrusted SOC when the
            # refusal scope is "all"). Sticky like a peer owner: keep the DP
            # claim so the retry driver re-fires once grid charging ends.
            if ev_start_hold is not None:
                _LOGGER.info(
                    "drain-precedence release: %s — EV start held (%s), "
                    "keeping DP claim (sticky)",
                    evse_id, ev_start_hold,
                )
                continue
            switch_entity = (
                self._ev._evse.get(evse_id, {}).get("switch", "")  # noqa: SLF001
            )
            if not switch_entity:
                # No switch configured — drop the claim; nothing to
                # dispatch and no retry can help.
                self._ev._paused_by_dp.discard(evse_id)  # noqa: SLF001
                self._ev._release_pause_dispatch_owner(evse_id, "dp")  # noqa: SLF001
                continue
            state = self._ev._get_evse_state(evse_id)  # noqa: SLF001
            # About to release cleanly (dispatch turn_on OR already on).
            # B8 ORDERING: the discards below MUST run before the onset
            # guard — the H-2 sticky machinery depends on that order.
            # Do NOT `continue` before them.
            self._ev._paused_by_dp.discard(evse_id)  # noqa: SLF001
            self._ev._release_pause_dispatch_owner(evse_id, "dp")  # noqa: SLF001
            if not state.get("is_on"):
                # v3 (funnel P0-#3) — inline onset gate for the DP
                # reversion turn-on. #3 has NEVER fired live (audit:
                # DP `TRANSITIONED`=0 over 21 nights), so this is cheap
                # latent insurance rather than a live-critical path.
                # In-suite test only; no direct funnel call because
                # `_apply_dp_reversion` uses `hass.services.async_call`
                # rather than the controller's action-emission shape.
                from homeassistant.util import dt as dt_util
                from .energy_pool import (
                    _evaluate_onset_gate,
                    _DEFAULT_ONSET_MAX_HOLD_H,
                )
                onset_permits, must_start_by_reached = _evaluate_onset_gate(
                    dt_util.now(),
                    getattr(self._ev, "_ev_charge_onset_enabled", False),  # noqa: SLF001
                    getattr(self._ev, "_ev_charge_onset_time", None),  # noqa: SLF001
                    _DEFAULT_ONSET_MAX_HOLD_H,
                    getattr(self, "_dp_must_start_by_min", None),
                )
                if not (onset_permits or must_start_by_reached):
                    # Held by onset — record the deferral and skip.
                    if not hasattr(self._ev, "_onset_deferred"):  # noqa: SLF001
                        self._ev._onset_deferred = set()  # noqa: SLF001
                    self._ev._onset_deferred.add(evse_id)  # noqa: SLF001
                    _LOGGER.info(
                        "charge-onset: deferring DP reversion turn-on "
                        "for %s (onset %r)",
                        evse_id,
                        getattr(self._ev, "_ev_charge_onset_time", None),  # noqa: SLF001
                    )
                    continue
                _od = getattr(self._ev, "_onset_deferred", None)  # noqa: SLF001
                if _od is not None:
                    _od.discard(evse_id)
                from .energy import _dp_actuation_permitted as _dp_ok
                if not _dp_ok(self):
                    # WIGTON-EVSE-EVIQO-1 Table B: bookkeeping drains, no
                    # command (raw call bypasses the backstop).
                    continue
                self.hass.async_create_task(
                    self.hass.services.async_call(
                        "switch", "turn_on",
                        {"entity_id": switch_entity},
                        blocking=False,
                    )
                )
                _LOGGER.info(
                    "drain-precedence: resumed EVSE %s (clean reversion)",
                    evse_id,
                )
        # H-2: only collapse the composed floor when the set is fully
        # drained. A deferred sticky member must continue to pin the
        # DP floor into `_apply_evse_battery_hold`'s max() (INV-DP3).
        if not self._ev._paused_by_dp:  # noqa: SLF001
            self._dp_decision_soc = None

    def _apply_dp_must_start_release(self, tou_period: str | None = None) -> None:
        """Must-start-by fire (INV-DP2 car-charge liveness).

        Called when the state machine reaches MUST_START_FORCED
        (deadline hit while still TRANSITIONED). Behavior is the same
        SHAPE as `_apply_dp_reversion` — release the DP pause + turn
        EVSEs back on — but the RATIONALE is different (must-start-by
        overrides drain-target arithmetic). We still honor STRONGER
        owner claims (a live grid-cap / load-shed / fill-priority hold
        outranks DP even at must-start-by; those owners are safety /
        cost holds that shouldn't be blown through by DP-liveness), but
        we do NOT defer on TOU period: INV-DP2 states the car MUST
        start by the deadline regardless of TOU.
        """
        self._cancel_dp_must_start_by_timer()
        # EC-DEGRADED-DATA-POLICY-1 D2c (operator ruling 2026-10-04, Q7):
        # must-start-by is "SHOULD start by" — demand side; it never
        # overrides breaker safety or an energy-savings hold. Computed ONCE
        # per fire (one CFG read, same D2b rule as the breaker chokepoint).
        # Review D D-HIGH-1: one shared EV-start gate (CFG switch/ledger
        # and, when the refusal scope is "all", an untrusted SOC tier).
        # Operator ruling 2026-10-04 (option 1): should-start-by is EXEMPT
        # from the untrusted-SOC refusal — the grid/CFG leg stays here; the
        # SOC leg routes through `_soc_untrusted_start_refused` (path
        # "should_start_by", in EV_UNTRUSTED_SOC_EXEMPT_PATHS).
        _start_hold = self._ev_start_hold_label()
        _soc_u = self._soc_untrusted_from_battery()
        from .energy_pool import _soc_untrusted_start_refused
        _held: list[tuple[str, str]] = []
        for evse_id in list(self._ev._paused_by_dp):  # noqa: SLF001
            # H-2 STICKY parity: safety/cost peer defer keeps the DP
            # claim so a later tick can retry the forced ON once the
            # peer clears (the sticky retry driver in `_dp_decision_tick`
            # re-runs `_apply_dp_reversion`, which defers to the same
            # owners). INV-DP2 liveness still does not gate on TOU period.
            _hold = None
            if evse_id in self._ev._paused_by_grid_cap:  # noqa: SLF001
                _hold = "grid_cap"
            elif evse_id in self._ev._paused_by_load_shed:  # noqa: SLF001
                _hold = "load_shed"
            elif evse_id in self._ev._paused_by_fill_priority:  # noqa: SLF001
                _hold = "fill_priority"
            # D2c — breaker safety: an arbitrage claim (either label: the
            # `breaker` pause is breaker safety, `redirect` is an energy-
            # savings hold — operator ruling) or the grid-charge switch
            # reading ON / unknown-with-ledger-ON.
            elif evse_id in self._ev._paused_by_arbitrage:  # noqa: SLF001
                _hold = "arbitrage_" + str(
                    self._ev._arbitrage_pause_reason.get(evse_id, "breaker")  # noqa: SLF001
                )
            elif _start_hold is not None:
                _hold = _start_hold
            elif _soc_untrusted_start_refused(
                self._ev, evse_id, "ev", "should_start_by",
                soc_untrusted=_soc_u,
            ):
                _hold = "soc_untrusted"
            # D2c — every other protective hold the clean reversion
            # already defers to (energy-savings / TOU / drain holds).
            elif evse_id in self._ev._paused_by_battery_drain:  # noqa: SLF001
                _hold = "battery_drain"
            elif evse_id in self._ev._paused_by_us:  # noqa: SLF001
                _hold = "tou"
            # B3 (resilience A8, operator ruling 2026-10-04 Q1): the blind-
            # window guard hold also wins. must-start-by is no longer that
            # guard's terminal release; its discharges are data returning
            # (sighted tick drains the set), max-defer with a passing
            # envelope, or the operator answering the held page below.
            elif evse_id in getattr(  # noqa: SLF001
                self._ev, "_paused_by_blind_window", (),
            ):
                _hold = "blind_window"
            if _hold is not None:
                _LOGGER.warning(
                    "drain-precedence must-start-by fire: %s — held by %s, "
                    "keeping DP claim (sticky; start deferred past deadline)",
                    evse_id, _hold,
                )
                _held.append((evse_id, _hold))
                continue
            switch_entity = (
                self._ev._evse.get(evse_id, {}).get("switch", "")  # noqa: SLF001
            )
            if not switch_entity:
                # No switch — drop claim; nothing dispatch can do.
                self._ev._paused_by_dp.discard(evse_id)  # noqa: SLF001
                self._ev._release_pause_dispatch_owner(evse_id, "dp")  # noqa: SLF001
                continue
            # Fix-up D-HIGH-2 + D-MED-2 (Batch 4) — route through the
            # explicit liveness-release helper (the enumeration contract's
            # sole exempt site is now covered-via-helper). must-start-by
            # IS the sanctioned INV-BW1 pressure signal → `has_pressure=True`
            # → the helper always releases + writes a decision_log row
            # with reason='dp_must_start_by'. Guard-covered (writes the
            # row) OR pause-held (row records refusal) — no silent
            # ensure-on ever leaves this site.
            release_permitted = self.blind_window_liveness_release(
                evse_id, reason="dp_must_start_by", has_pressure=True,
            )
            if not release_permitted:
                # Defensive: with has_pressure=True the helper always
                # returns True; a False here means an implementation
                # regression. Keep the DP claim sticky rather than
                # silently discarding, so a later tick can retry.
                _LOGGER.warning(
                    "drain-precedence must-start-by fire: %s — liveness "
                    "helper refused release under has_pressure=True; "
                    "keeping DP claim (invariant regression?)",
                    evse_id,
                )
                continue
            state = self._ev._get_evse_state(evse_id)  # noqa: SLF001
            self._ev._paused_by_dp.discard(evse_id)  # noqa: SLF001
            self._ev._release_pause_dispatch_owner(evse_id, "dp")  # noqa: SLF001
            # Fix-up D-HIGH-3 (Batch 6) — grant per-epoch ride authority
            # + drop any blind-window pause claim BEFORE the dispatch.
            # Ordering matters: the guard consults membership on the
            # NEXT tick, so the grant must be visible before this tick
            # returns. The must-start-by timer was already cancelled
            # in `_cancel_dp_must_start_by_timer` above, so without the
            # ride authority the next tick's pause leg would strand
            # the car (D-HIGH-3).
            try:
                self._ev.grant_liveness_ride_authority(evse_id)  # noqa: SLF001
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "grant_liveness_ride_authority raised (swallowed)",
                    exc_info=True,
                )
            from .energy import _dp_actuation_permitted as _dp_ok
            if not state.get("is_on") and _dp_ok(self):
                # WIGTON-EVSE-EVIQO-1 Table B: the call is gated; the DP
                # claim above still drains (raw call bypasses the backstop).
                self.hass.async_create_task(
                    self.hass.services.async_call(
                        "switch", "turn_on",
                        {"entity_id": switch_entity},
                        blocking=False,
                    )
                )
                _LOGGER.info(
                    "drain-precedence must-start-by fire: forced EVSE %s ON "
                    "(deadline reached)",
                    evse_id,
                )
        # Sticky-safe floor collapse (INV-DP3 parity with reversion).
        if not self._ev._paused_by_dp:  # noqa: SLF001
            self._dp_decision_soc = None
        # D2c — a start held past its deadline: log (above), NM notify the
        # operator, and emit an anomaly row so the operator can tune or
        # intervene. One fire per armed deadline (the timer is one-shot).
        if _held:
            self._report_must_start_by_held(_held)

    def _report_must_start_by_held(self, held: list[tuple[str, str]]) -> None:
        """D2c held-past-deadline report: NM page + anomaly row. Never raises."""
        if getattr(self, "_rate_plan_none", False) is True:
            # WIGTON-EVSE-EVIQO-1 Table A: with no rate plan no hold can
            # exist; never page "Car charging start held".
            return
        desc = ", ".join(f"{e} ({h})" for e, h in held)
        try:
            self.hass.async_create_task(
                self._send_nm_alert(
                    title="Car charging start held",
                    message=(
                        "A car was due to start charging but URA held it "
                        f"for safety or savings: {desc}. It will start once "
                        "the hold clears. Start it by hand if you need it now."
                    ),
                    severity="medium",
                    hazard_type="ev_must_start_by_held",
                    location="garage",
                )
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("must-start-by held NM failed (swallowed)", exc_info=True)
        try:
            from ..const import DOMAIN
            from .anomaly_event import (
                AnomalyEvent, AnomalySeverity, AnomalyType, build_context_json,
            )
            db = self.hass.data.get(DOMAIN, {}).get("database")
            if db is None:
                return
            from homeassistant.util import dt as dt_util
            evt = AnomalyEvent(
                coordinator="energy",
                type="ev_must_start_by_held",
                severity=AnomalySeverity.WARNING,
                anomaly_type=AnomalyType.POINT_IN_TIME,
                detected_at=dt_util.utcnow().isoformat(),
                payload=build_context_json(
                    source_signal="dp_must_start_by",
                    extra={"held": [[e, h] for e, h in held]},
                ),
            )
            self.hass.async_create_task(db.save_anomaly_event(evt))
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "must-start-by held anomaly failed (swallowed)", exc_info=True,
            )

    def _post_excess_solar_bookkeeping(self, pre_dp_set: set) -> None:
        """Post-yield bookkeeping — persist + A-HIGH-1 orphan-floor collapse.

        Called from the excess-solar caller after
        `determine_excess_solar_actions` returns. Two responsibilities:

        1. **H-1 persistence** — if the yield mutated `_paused_by_dp`
           (an excess-solar claim of a sticky orphan), schedule a
           `_save_evse_state` so a restart mid-yield does not resurrect
           the yielded EVSE from stale KV.

        2. **A-HIGH-1 orphan-floor collapse** — if the yield DRAINED
           the DP set (last sticky member just claimed by excess),
           mirror `_apply_dp_reversion`'s tail (:4126-4127 + :4072):
           collapse the composed DP floor (`_dp_decision_soc` → None)
           and cancel the must-start-by timer. The sticky retry driver
           in `_dp_decision_tick` (:~3518) is gated on a NON-empty
           `_paused_by_dp` AND the kill-switch hoist requires `not
           _dp_on`; neither runs after a yield-to-excess-solar drain,
           so nothing else will clear the pinned floor → DP reserve
           stays high into evening peak, blocking battery arbitrage /
           attain paths (money loss).
        """
        if pre_dp_set != self._ev._paused_by_dp:  # noqa: SLF001
            self.hass.async_create_task(self._save_evse_state())
            if not self._ev._paused_by_dp:  # noqa: SLF001
                self._dp_decision_soc = None
                self._cancel_dp_must_start_by_timer()

    def _reconcile_dp_excess_on_restore(self) -> None:
        """B-M1 fix-up: restore-reconcile for torn mid-yield restart shapes.

        Called from `_restore_evse_state` immediately after the DP
        carrier + pause-set restore complete. Two shapes to handle:

        1. **Double membership** — id in BOTH `_paused_by_dp` AND
           `_excess_solar_active`. Excess wins (the yield-intent is
           fresher than the DP-hold-intent by construction). Drop the
           DP membership + "dp" dispatch owner; log INFO.

        2. **DP-only orphan of a yield** — id in `_paused_by_dp` AND
           NOT in `_excess_solar_active` AND carrier is HOLD_ONLY AND
           the physical switch is ON. This is the classic torn write
           (yield discarded DP, added excess, crashed before flush;
           only the DP row survived to the KV). Honor the DP-pause
           intent — command switch OFF. The next decision tick may
           legitimately re-yield if excess conditions still hold, but
           the peak/off-conditions branches (which only iterate
           `_excess_solar_active`) cannot rescue this shape.

        TRANSITIONED / MUST_START_FORCED post-restore are left alone —
        the sticky retry driver + must-start-by timer will handle
        those; only HOLD_ONLY is the "yield territory" shape.
        """
        try:
            dp_state_val = None
            try:
                dp_state_val = self._dp_carrier.state.value
            except Exception:  # noqa: BLE001
                dp_state_val = None
            _mutated = False
            for eid in list(self._ev._paused_by_dp):  # noqa: SLF001
                # Shape (1): torn double-membership.
                if eid in self._ev._excess_solar_active:  # noqa: SLF001
                    self._ev._paused_by_dp.discard(eid)  # noqa: SLF001
                    self._ev._release_pause_dispatch_owner(  # noqa: SLF001
                        eid, "dp",
                    )
                    _mutated = True
                    _LOGGER.info(
                        "restore-reconcile: %s in both _paused_by_dp AND "
                        "_excess_solar_active — excess wins, dropping DP "
                        "membership + owner",
                        eid,
                    )
                    continue
                # Shape (2): DP-only orphan + HOLD_ONLY + physically ON.
                if dp_state_val != "hold_only":
                    continue
                switch_entity = (
                    self._ev._evse.get(eid, {}).get("switch", "")  # noqa: SLF001
                )
                if not switch_entity:
                    continue
                try:
                    state = self._ev._get_evse_state(eid)  # noqa: SLF001
                except Exception:  # noqa: BLE001
                    continue
                if not state.get("is_on"):
                    continue
                from .energy import _dp_actuation_permitted as _dp_ok
                if not _dp_ok(self):
                    # WIGTON-EVSE-EVIQO-1 Table B: no command (raw call
                    # bypasses the backstop).
                    continue
                _LOGGER.info(
                    "restore-reconcile: %s DP-paused (HOLD_ONLY) but "
                    "physically ON with no excess claim — commanding OFF "
                    "to honor DP-pause intent (torn-restart shape)",
                    eid,
                )
                try:
                    self.hass.async_create_task(
                        self.hass.services.async_call(
                            "switch", "turn_off",
                            {"entity_id": switch_entity},
                            blocking=False,
                        )
                    )
                except Exception:  # noqa: BLE001
                    _LOGGER.debug(
                        "restore-reconcile turn_off dispatch failed for %s",
                        eid, exc_info=True,
                    )
            # D2-MED-1: persist the reconciled membership so the
            # evse_dp_paused KV cannot outlive it across a second
            # restart (shape-1 drop is RAM-only without this).
            if _mutated:
                self.hass.async_create_task(self._save_evse_state())
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "restore-reconcile raised (swallowed)", exc_info=True,
            )

    def _cancel_dp_must_start_by_timer(self) -> None:
        """Idempotent cancel of the must-start-by point-in-time listener."""
        unsub = getattr(self, "_dp_must_start_unsub", None)
        if unsub is not None:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "drain-precedence must-start-by unsub raised (swallowed)",
                    exc_info=True,
                )
            self._dp_must_start_unsub = None

    def _arm_dp_must_start_by_timer(self, fire_at) -> None:
        """Arm the must-start-by point-in-time fire (INV-DP2 liveness).

        Chained pattern lifted from `_arm_tou_boundary_listener`:
            - idempotent re-arm (cancel any prior handle first),
            - swallow `async_track_point_in_time` absence in test bootstraps,
            - skip fires already-in-past (KV-restore path may restore a
              deadline that's already elapsed → handled by the eval on the
              next tick),
            - callback `_on_dp_must_start_by` runs `_apply_dp_must_start_release`
              and does NOT re-arm (fires once per TRANSITIONED window;
              cleaned up by reversion or must-start-fire itself).

        KV-resurrection: `restore_from_blob` (energy_drain_precedence.py:
        333) already rejects expired deadlines on boot, so a stored
        `must_start_by_dt` that's still in the future can be handed to
        this arm helper straight from the restored carrier.
        """
        if async_track_point_in_time is None:
            return
        self._cancel_dp_must_start_by_timer()
        try:
            from homeassistant.util import dt as dt_util
            now_local = dt_util.now()
            if fire_at <= now_local:
                _LOGGER.debug(
                    "drain-precedence must-start-by fire %s already in the past "
                    "(now=%s) — not arming; next decision tick will handle",
                    fire_at, now_local,
                )
                return
        except Exception:  # noqa: BLE001
            pass
        try:
            self._dp_must_start_unsub = async_track_point_in_time(
                self.hass, self._on_dp_must_start_by, fire_at,
            )
            _LOGGER.info(
                "drain-precedence: must-start-by fire armed at %s",
                fire_at.isoformat() if hasattr(fire_at, "isoformat") else fire_at,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "drain-precedence: async_track_point_in_time failed for %s "
                "— must-start-by fire not armed (decision cycle backstop)",
                fire_at, exc_info=True,
            )
            self._dp_must_start_unsub = None

    async def _on_dp_must_start_by(self, _now) -> None:
        """Point-in-time callback: drive MUST_START_FORCED + release."""
        # Clear handle first — this fire is one-shot.
        self._dp_must_start_unsub = None
        if getattr(self, "_ec_stopping", False) is True:
            return  # EC-SHUTDOWN-SAVE-AFTER-WRITER-CLOSED-1: no actuation
        try:
            from .energy_drain_precedence import DPState, try_transition
            from homeassistant.util import dt as dt_util
            carrier = getattr(self, "_dp_carrier", None)
            if carrier is not None and carrier.state == DPState.TRANSITIONED:
                try_transition(
                    carrier, DPState.MUST_START_FORCED, now_provider=dt_util.now,
                )
            tou_period = None
            try:
                tou_period = self._tou.get_current_period()
            except Exception:  # noqa: BLE001
                pass
            self._apply_dp_must_start_release(tou_period=tou_period)
            # Drive carrier to HOLD_ONLY after release fires so a
            # subsequent tick sees a clean idle state.
            if carrier is not None and carrier.state == DPState.MUST_START_FORCED:
                try_transition(
                    carrier, DPState.HOLD_ONLY, now_provider=dt_util.now,
                )
            self.hass.async_create_task(self._save_evse_state())
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "drain-precedence must-start-by fire callback raised (swallowed)",
                exc_info=True,
            )

    @callback
    def _arm_tou_boundary_listener(self) -> None:
        """v5.17.3 D1: arm at-boundary point-in-time listener.

        Fires ONE extra ``_async_decision_cycle`` at
        ``(next_boundary + TOU_BOUNDARY_TICK_DELAY_S)`` — real wall clock,
        NO now-override. The cycle evaluates the actual just-started
        period exactly like a periodic tick would; the +5s guard rides
        past the second-of-boundary edge so `get_current_period` reliably
        reports the new period. This boundary tick IS the first post-
        transition tick — it consumes `tou_transition_into` naturally, so
        the following periodic tick sees no edge.

        KILL SWITCH: if ``TOU_BOUNDARY_TICK_DELAY_S < 0`` this function
        returns EARLY without registering any listener — the feature is
        cleanly disabled with zero live code paths touched.

        Cancels any existing handle first so re-arm from the periodic
        path is idempotent (never double-fires at the same boundary).
        Reads the next boundary via
        ``TOURateEngine.get_next_period_change_dt`` (energy_tou.py). If
        no boundary is found within the lookahead window (pathological,
        e.g. flat-rate schedule) we simply do not arm and rely on the
        periodic timer.

        The callback `_on_tou_boundary` awaits one `_async_decision_cycle`
        and re-arms via this helper (chained self-healing arm). Re-arm
        computes the NEXT boundary from the post-transition wall clock,
        which naturally advances past the just-consumed one — no tight
        re-fire loop.
        """
        # KILL SWITCH — negative delay disables the feature entirely.
        if TOU_BOUNDARY_TICK_DELAY_S < 0:
            return
        # EC-SHUTDOWN-SAVE-AFTER-WRITER-CLOSED-1: never re-arm after stop.
        if getattr(self, "_ec_stopping", False) is True:
            return
        # Runtime absence of helper (test bootstraps that predate v5.17.3):
        # silently no-op so those tests stay green. In production this would
        # indicate an HA API change — warn ONCE per process, then stay quiet.
        if async_track_point_in_time is None:
            global _ATP_ABSENCE_WARNED
            if not _ATP_ABSENCE_WARNED:
                _ATP_ABSENCE_WARNED = True
                _LOGGER.warning(
                    "TOU boundary tick unavailable: async_track_point_in_time "
                    "missing (HA API change?) — feature disabled"
                )
            return

        # Cancel any existing arm (idempotent re-arm).
        if self._tou_boundary_unsub is not None:
            try:
                self._tou_boundary_unsub()
            except Exception:  # noqa: BLE001
                _LOGGER.debug("prior TOU boundary unsub raised", exc_info=True)
            self._tou_boundary_unsub = None

        try:
            from datetime import timedelta as _td
            from homeassistant.util import dt as dt_util
            next_boundary = self._tou.get_next_period_change_dt()
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "get_next_period_change_dt raised — boundary listener not armed",
                exc_info=True,
            )
            return
        if next_boundary is None:
            _LOGGER.debug(
                "No TOU boundary found within lookahead — periodic timer only"
            )
            return

        fire_at = next_boundary + _td(seconds=int(TOU_BOUNDARY_TICK_DELAY_S))
        # If the fire time is already in the past (arm invoked mid-tick
        # by a periodic self-heal race), skip — the next periodic tick or
        # next re-arm will pick up the following boundary. Prevents HA
        # raising for a past point-in-time.
        try:
            now_local = dt_util.now()
            if fire_at <= now_local:
                _LOGGER.debug(
                    "boundary fire time %s already in the past (now=%s) "
                    "— skipping this boundary",
                    fire_at, now_local,
                )
                return
        except Exception:  # noqa: BLE001
            pass
        try:
            self._tou_boundary_unsub = async_track_point_in_time(
                self.hass, self._on_tou_boundary, fire_at,
            )
            _LOGGER.info(
                "at-boundary TOU tick armed: fire=%s boundary=%s delay=%ss",
                fire_at.isoformat(),
                next_boundary.isoformat(),
                int(TOU_BOUNDARY_TICK_DELAY_S),
            )
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "async_track_point_in_time failed for %s — periodic timer only",
                fire_at,
                exc_info=True,
            )
            self._tou_boundary_unsub = None

    async def _on_tou_boundary(self, _now) -> None:
        """Fire one at-boundary decision cycle (real wall clock), then re-arm.

        Real `dt_util.now()` — no synthetic clock. The +5s delay applied
        at arm-time already carries us past the boundary edge, so
        `get_current_period()` returns the NEW period.

        Re-arm happens in `finally` so a raised decision cycle can't
        leave the boundary listener dead (self-healing). Concurrency
        with the periodic tick is handled by the `_cycle_in_flight` guard
        inside `_async_decision_cycle`.
        """
        try:
            try:
                _LOGGER.info(
                    "at-boundary TOU tick: evaluating period=%s (real clock, +%ss)",
                    self._tou.get_current_period(),
                    int(TOU_BOUNDARY_TICK_DELAY_S),
                )
            except Exception:  # noqa: BLE001
                pass
            await self._async_decision_cycle()
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "at-boundary TOU decision cycle raised (swallowed)",
                exc_info=True,
            )
        finally:
            # Clear old handle — this one has fired.
            self._tou_boundary_unsub = None
            self._arm_tou_boundary_listener()

    def _register_l1_circuit_listener(self) -> None:
        """EV-L1-CHARGING-STATUS-1 D3: follow the configured circuit sensor."""
        entity_id = self._smart_plugs.l1_circuit_entity
        if not entity_id:
            return
        from homeassistant.helpers.event import async_track_state_change_event
        from homeassistant.util import dt as dt_util

        @callback
        def _on_circuit_change(event) -> None:
            self._smart_plugs.note_l1_circuit_state(
                event.data.get("new_state"), dt_util.now()
            )

        # Seed first: a sensor that never appears still starts an outage.
        self._smart_plugs.note_l1_circuit_state(
            self.hass.states.get(entity_id), dt_util.now()
        )
        self._unsub_listeners.append(
            async_track_state_change_event(
                self.hass, [entity_id], _on_circuit_change
            )
        )

    async def _check_l1_circuit_unavailable(self) -> None:
        """One low-severity page per outage of the L1 circuit sensor."""
        from homeassistant.util import dt as dt_util
        if not self._smart_plugs.take_l1_unavailable_page(dt_util.now()):
            return
        await self._send_nm_alert(
            "L1 charger power sensor not reporting",
            "The power sensor for the L1 charger circuit has given no reading "
            "for over an hour. A charger socket is on, but charging shows as "
            "off until the sensor is back.",
            severity="low",
            hazard_type="l1_circuit_unavailable",
            location="energy",
        )

    async def _async_decision_cycle(self, _now=None) -> None:
        """Run the decision cycle (periodic OR at-boundary tick).

        v5.17.3 D1: also invoked once per TOU boundary via
        `_on_tou_boundary`. The `_cycle_in_flight` guard prevents the
        boundary tick and the periodic tick from running concurrently
        and racing shared strategy stamps (`_last_reserve_level_desired`,
        `_last_battery_decision`). The guard is a bool (event-loop is
        single-threaded, no asyncio.Lock needed): read-then-set is atomic
        because there's no `await` between them.
        """
        if not self._enabled:
            return
        if getattr(self, "_ec_stopping", False) is True:
            return  # EC-SHUTDOWN-SAVE-AFTER-WRITER-CLOSED-1
        if self._cycle_in_flight:
            _LOGGER.debug(
                "decision cycle already in flight — skipping re-entrant tick"
            )
            return
        self._cycle_in_flight = True
        # Fix-up A#3: hand the bill predictor the live utility config BEFORE
        # the body's accumulate(), so a configured install never shows a
        # first-tick ec_uncorrected prediction.
        try:
            self._push_bill_forecast_inputs()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("bill forecast input push failed", exc_info=True)
        # R3b ENTRY-RESET: a body that raises before the capture reconciles
        # toward OFF (I-3 fail-safe).
        self._dtg_tick_capture = (False, None, "no_decision")
        try:
            await self._decision_cycle_body()
        finally:
            # R3b: the ONE DTG reconcile per cycle, on every exit path of
            # the body (normal, early return, exception).
            try:
                await self._dtg_reconcile_tick()
            except Exception:  # noqa: BLE001
                _LOGGER.warning("DTG reconcile tick failed", exc_info=True)
            try:
                await self._check_l1_circuit_unavailable()
            except Exception:  # noqa: BLE001
                _LOGGER.warning("L1 circuit check failed", exc_info=True)
            # Build 2: schedule (never await) the monthly RTE measurement.
            try:
                _rm = getattr(self, "_rte_measurer", None)
                # WIGTON-EVSE-EVIQO-1 Table A: no battery → no monthly RTE
                # measurement (and so no RTE page).
                if _rm is not None and getattr(self, "_battery_configured", True) is not False:
                    from homeassistant.util import dt as _dt_rm
                    _rm.maybe_schedule(_dt_rm.now())
            except Exception:  # noqa: BLE001
                _LOGGER.debug("RTE measure scheduling failed", exc_info=True)
            self._cycle_in_flight = False
            # EC-BILL-UTILITY-DIVERGENCE-FROM-STATS-1 (Rev 2 H1): SCHEDULE the
            # hourly utility-statistics refresh as a tracked background task.
            # Never awaited here: the cycle's runtime is independent of the
            # recorder query's runtime (INV-2). Sync + exception-guarded.
            try:
                self._maybe_schedule_utility_refresh()
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "utility stats refresh scheduling raised (swallowed)",
                    exc_info=True,
                )
            # EC-COST-AND-FORECAST-MATH-1 Build 2 review B1: forecast fetch,
            # tomorrow refresh, DB reads and the 21:00 log run OFF the tick
            # as a single-flight tracked background task (INV-2 sibling).
            try:
                self._maybe_schedule_forecast_refresh()
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "forecast refresh scheduling raised (swallowed)",
                    exc_info=True,
                )
            # v5.17.3 D1: self-heal the boundary listener from the periodic
            # path too — if a prior `_arm_tou_boundary_listener` failed
            # (transient exception, HA not-yet-running edge), each periodic
            # tick tries again. Cheap: the arm helper is idempotent and
            # no-ops when a valid handle is already stored or when the
            # kill-switch constant is negative.
            if (
                self._tou_boundary_unsub is None
                and TOU_BOUNDARY_TICK_DELAY_S >= 0
            ):
                self._arm_tou_boundary_listener()

    async def _decision_cycle_body(self) -> None:
        """Actual decision-cycle body (extracted for re-entrancy guard)."""
        self._maybe_reset_daily()

        try:
            # Get current TOU state
            period = self._tou.get_current_period()
            season = self._tou.get_season()

            # Check for period transition. v5.17.3 D1: when the at-boundary
            # tick fires (+5s after transition) THIS is the first tick that
            # sees the new period, so `_last_period` advances here and the
            # subsequent periodic tick sees no edge — no double-consume.
            new_period = self._tou.check_period_transition()
            if new_period:
                self._tou_transition_count += 1
                # v4.6.9 D3: TOU transition is a user-visible decision event.
                self._record_decision(
                    action=f"tou_transition_{new_period}",
                    reason=f"TOU period changed to {new_period}",
                    target_entity=None,
                )
                # v3.13.3: Track SOC at peak start for battery degradation detection
                if new_period == "peak":
                    soc = self._battery.battery_soc
                    if soc is not None:
                        self._soc_at_peak_baseline.update(float(soc))

            # Battery decision — v4.5.0 D1: pass `now` for charge-window math
            # and `tou_transition_into` so chunk-lock resets on entry to off_peak.
            # arbitrage_solar_attainability_ladder D1: also snapshot the
            # current EV charging load so BatteryStrategy._classify_attain_rung
            # can run rung-1 (solar redirect) projection. Wrapped in try/except
            # so a stale EVSE power sensor cannot break the battery decision.
            from homeassistant.util import dt as dt_util
            try:
                ev_load_w = self._ev.current_charging_load_w()
            except Exception:  # noqa: BLE001
                ev_load_w = None
            decision = self._battery.determine_mode(
                period, season,
                now=dt_util.now(),
                tou_transition_into=new_period,
                ev_load_w=ev_load_w,
            )
            # EC strategy revision build 2 (R3b): CAPTURE this tick's DTG
            # desire (the one export_planned_today predicate + stop level)
            # BEFORE the first await; reconciled in the cycle's finally.
            self._dtg_tick_capture = tuple(getattr(
                self._battery, "_tick_dtg_desired", (False, None, "none"),
            ))
            # EC-DEGRADED-DATA-POLICY-1 D2a — CAPTURE the SOC-trust verdict
            # THIS tick's determine_mode produced, BEFORE the first await
            # below (plan review #2 R2-1: `_evaluate_battery` re-runs
            # determine_mode and can overwrite `_tick_soc_source` across the
            # awaits). Threaded verbatim as a kwarg into both arbitrage
            # dispatch calls — never re-read at release time.
            _soc_untrusted = self._soc_untrusted_from_battery()
            # Operator ruling 2026-10-04 (scope "all"): stamp THIS tick's
            # verdict on both charger tiers, synchronously, before the
            # first await — every EV/plug turn-on site consults the stamp
            # (`energy_pool._soc_untrusted_start_refused`), never the live
            # battery tier.
            self._stamp_ev_start_soc_verdict(_soc_untrusted)
            # Review D D-HIGH-1 — EV-start gate for THIS tick, captured
            # before the first await. The drain-precedence tick below runs
            # BEFORE the breaker chokepoint dispatches this decision's CFG
            # turn_on, so it must see the decision's grid-charge intent
            # (not only the switch/ledger, which still read the pre-tick
            # state). Threaded verbatim into `_dp_decision_tick`.
            _ev_start_hold = self._ev_start_hold_label(
                decision_grid_charge=bool(decision.get("charge_from_grid", False)),
                soc_untrusted=_soc_untrusted,
            )
            # dp-drain-target-value-stamp — CAPTURE the value THIS tick's
            # determine_mode stamped (None outside off_peak drain-branch).
            # Grab it BEFORE the first await below so a concurrent tick
            # (there aren't any today, but this is future-proofing) cannot
            # overwrite before DP consumes it. Threaded verbatim into
            # _dp_decision_tick + _run_dp_shadow_eval so BOTH R2 paths use
            # THIS tick's composed floor, not the static R1 knob.
            _drain_target = getattr(
                self._battery, "_offpeak_drain_branch_target", None,
            )
            # EC-OUTAGE-LEDGER D-L1/D-L2(ii): evidence ledger, AFTER
            # determine_mode returns (so it runs whatever early return the
            # decision took: grid disconnect, fully blind) and BEFORE the
            # first await below (so a later exception in this body cannot
            # skip it). Synchronous, pure state reads, fire-and-forget DB
            # writes; never raises.
            self._outage_ledger_tick()
            # EC storm Stage B D-B2/D-B3: drain the decision's queued ledger
            # rows (code drift, memory cleared). Same placement contract.
            self._inclement_rows_tick()
            # EC storm Stage B D-B7 Storm Guard trip-wire (notice only) and
            # the ONE NM per inclement grid-buy episode start. Same
            # placement contract (sync, before the first await).
            self._storm_guard_tick()
            self._grid_buy_notify_tick()
            # EC strategy revision b2a: R2 zero-fire trip-wire (drains the
            # battery's queue; one NM per night). Same placement contract.
            self._buffer_need_tripwire_tick()

            # v4.3.0 D4: Arbitrage cycle accounting — fire-and-forget DB write.
            # When arbitrage_active and SOC has risen since the previous cycle,
            # log a row capturing the kWh charged this cycle and the savings vs.
            # the displaced-rate counterfactual (peak in summer, mid_peak in
            # shoulder/winter). Executed BEFORE actions so we measure the
            # state-as-observed, not state-after-control.
            try:
                await self._account_arbitrage_cycle(decision, period, season)
                await self._refresh_arbitrage_status_cache()
            except Exception:  # never let accounting break the cycle
                # v4.5.20: was debug — HIGH-severity periodic-closure shape.
                # This is the exact function signature the v4.5.17 NameError
                # lived in. A failure here silently breaks arbitrage savings
                # accounting; user-visible only via savings sensor reading
                # zero/stale for weeks. Escalate to WARNING + exc_info.
                _LOGGER.warning(
                    "Arbitrage cycle accounting skipped — savings sensors "
                    "may not reflect this cycle's activity",
                    exc_info=True,
                )

            # EC-COST-AND-FORECAST-MATH-1 Build 2 D8: feed the shadow arm
            # today's forecast temp from the CACHE only (sync, no await) so
            # the E5 generate_prediction below sees it. The fetch + D3/D4/D5
            # refresh + log run as a tracked background task scheduled in
            # _async_decision_cycle's finally (review B1: never on the tick).
            try:
                self._apply_cached_shadow_temp(dt_util.now())
            except Exception:  # noqa: BLE001
                _LOGGER.debug("D8 cached shadow temp failed", exc_info=True)

            # C1: EVSE battery hold — if any EVSE is charging, override battery
            # reserve to captured SOC so battery doesn't discharge to cover EV load.
            # Capture SOC once when hold starts to avoid ratchet-down effect.
            if self._is_any_evse_charging():
                if not self._evse_battery_hold_active:
                    # First cycle detecting EVSE charge — capture SOC
                    soc = decision.get("soc")
                    self._evse_hold_soc = int(soc) if soc is not None else None
                decision = self._apply_evse_battery_hold(decision)
                self._evse_battery_hold_active = True
            else:
                self._evse_battery_hold_active = False
                self._evse_hold_soc = None

            # Add EVSE hold status to decision for sensor visibility
            decision["evse_battery_hold"] = self._evse_battery_hold_active

            # Session B2b-ii — drain-precedence state machine + actuation.
            # Guarded by `is_dp_enabled(self)` per plan §127-135; when
            # disabled the ENTIRE block is skipped byte-identical to
            # pre-slice (mutation test (c) — disabled-silent). The tick
            # driver mutates the carrier + returns a decision; on the
            # HOLD_ONLY → HOLD_PRE_EVAL / HOLD_PRE_EVAL → TRANSITIONED
            # edges we call the sibling actuation methods. Reversion +
            # must-start-by fire are handled by the timer callback + the
            # charging-stopped branch below.
            try:
                self._dp_decision_tick(
                    decision, period, ev_load_w,
                    drain_target_soc=_drain_target,
                    ev_start_hold=_ev_start_hold,
                )
            except _DPSkip:
                pass
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "drain-precedence tick raised (swallowed)", exc_info=True,
                )

            # v5.17.1 fix-up (B-MED-1): eager-persist the arbitrage chunk
            # latch on the CHARGE→HOLD transition. Without this, a reboot
            # in the window between the completion tick and the next
            # 15-min periodic save loses the latch → resurrects the
            # 2026-07-14 incident on restart. Cheap: single KV write,
            # only fires on the transition edge (not per-tick), reuses
            # `_save_evse_state` which already carries the latch payload.
            try:
                _completed_now = bool(
                    getattr(self._battery, "_arbitrage_chunk_completed", False)
                )
                _last_completed = getattr(
                    self, "_last_arbitrage_chunk_completed", False,
                )
                if _completed_now and not _last_completed:
                    self.hass.async_create_task(self._save_evse_state())
                    _LOGGER.info(
                        "Arbitrage chunk completed — eager latch persist "
                        "scheduled (reboot-safe HOLD on restart)"
                    )
                # v5.17.3 D2 (Tier-3 D-MED-2): mirror the eager-persist on the
                # TRUE→FALSE edge (chunk reset — normally fires from
                # `BatteryStrategy.reset_arbitrage_chunk` on TOU transition
                # INTO off_peak, energy_battery.py:2703). Without this, a
                # restart ≤15min after off_peak entry restores a stale
                # `completed=True` latch and would HOLD the fresh chunk
                # instead of charging. Same cheap KV write, edge-only.
                elif _last_completed and not _completed_now:
                    self.hass.async_create_task(self._save_evse_state())
                    _LOGGER.info(
                        "Arbitrage chunk reset — eager latch-clear persist "
                        "scheduled (fresh chunk safe on restart)"
                    )
                self._last_arbitrage_chunk_completed = _completed_now
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "eager latch persist scheduling failed (swallowed)",
                    exc_info=True,
                )

            self._last_battery_decision = decision

            # v4.6.9 D3: Record battery strategy decision in the ring buffer.
            # Only record when the mode has actions (non-trivial decision) or
            # when EVSE hold is active — avoids flooding the buffer with idle cycles.
            _bat_actions = decision.get("actions", [])
            if _bat_actions or decision.get("evse_battery_hold"):
                _bat_target: str | None = (
                    _bat_actions[0].get("target") if _bat_actions else None
                )
                self._record_decision(
                    action=f"battery_{decision.get('mode', 'unknown')}",
                    reason=decision.get("reason", ""),
                    target_entity=_bat_target,
                )

            # v4.7.6 fix-up B-M3: snapshot the runtime-mutable EV thresholds
            # once at the start of the actuation block. `_fill_priority_soc`
            # has a sync setter (FillPrioritySOCNumber.async_set_native_value
            # → set_fill_priority_soc) that can land between reads inside
            # this tick. Without a snapshot, the drain branch and the fill
            # priority branch (and the NM trip message) could each observe a
            # different value within the same tick.
            #
            # v4.7.6.1 D1: snapshot _excess_solar_soc too — same race now
            # that ExcessSolarSOCNumber.async_set_native_value can land
            # between the excess-solar branch read at line ~2192 and any
            # downstream readers. Mirrors the B-M3 fix exactly.
            # EC-SOC-LADDER-XVALIDATE-1 D2: read the tick snapshot through
            # the safe-ordered accessor so a live Number inversion cannot
            # flip a band polarity mid-tick. `_ladder_tick` is authored
            # ONCE within the actuation block and threaded through every
            # downstream reader in this tick (drain gate, fill-priority
            # gate, plug drain gate, NM trip message). Sub-branches read
            # the tick-local names (fill_priority_soc_tick / etc.), never
            # re-call the accessor mid-tick — that would re-introduce the
            # B-M3 mid-tick race the snapshot fixes.
            _ladder_tick = self.safely_ordered_ladder()
            _fp = _ladder_tick.get("fill_priority_soc")
            _es = _ladder_tick.get("excess_solar_soc")
            _evd = _ladder_tick.get("ev_battery_drain_soc")
            fill_priority_soc_tick = (
                int(_fp) if _fp is not None else int(self._fill_priority_soc)
            )
            excess_solar_soc_tick = (
                int(_es) if _es is not None else int(self._excess_solar_soc)
            )
            ev_battery_drain_soc_tick = (
                int(_evd) if _evd is not None else int(self._ev_battery_drain_soc)
            )

            # Execute actions (skipped in observation mode)
            if not self._observation_mode:
                # WIGTON-EVSE-EVIQO-1 fix-up (Review B #2): under rate plan
                # `none` hand back any charger / plug / current limit URA
                # itself still holds (restored from the DB). No-op unless
                # `_rate_plan_none` (never at Madrone) and something is held.
                await self._release_own_holds_for_no_rate_plan()
                # Fix-up B-CRIT-1 / B-CRIT-2 — BREAKER-SAFETY CHOKEPOINT.
                # Extracted into _execute_breaker_safe_dispatch so the
                # ordering invariant is directly unit-testable. See the
                # helper's docstring for the full invariant statement.
                (
                    pause_reason,
                    pause_requested,
                    grid_charge_intent,
                ) = await self._execute_breaker_safe_dispatch(
                    decision, period, soc_untrusted=_soc_untrusted,
                )

                # Pass-2 fix-up — RESTORE pool TOU + EV TOU calls
                # collateral-deleted by the chokepoint refactor.
                # Extracted into `_dispatch_post_decision_tou_and_arbitrage`
                # so a coordinator-tick integration test can pin that
                # both calls actually fire AND `grid_charge_on` threads
                # live (leg-2 of the bidirectional breaker invariant).
                # See helper docstring for ordering recap.
                await self._dispatch_post_decision_tou_and_arbitrage(
                    period=period,
                    pause_reason=pause_reason,
                    pause_requested=pause_requested,
                    grid_charge_intent=grid_charge_intent,
                    soc_untrusted=_soc_untrusted,
                )

                # C2: Excess solar EVSE charging
                if self._excess_solar_enabled:
                    soc = self._battery.battery_soc
                    remaining = self._battery.solcast_remaining
                    # v4.7.6.1 D1: read tick-snapshot, not live attr — same
                    # race-mitigation pattern as fill_priority_soc_tick.
                    # Sticky-DP yield: pass the DP carrier state so
                    # `determine_excess_solar_actions` can distinguish a
                    # deferred-reversion orphan (HOLD_ONLY sticky in
                    # `_paused_by_dp`) from an active BAEC transition.
                    # See docs/planning/PLANNING_dp_sticky_yields_to_excess_solar.md.
                    # Sent as `.value` (plain str) to keep energy_pool
                    # free of a DP-module import — mirrors how `period`
                    # is threaded.
                    _dp_state_val = None
                    try:
                        _dp_state_val = self._dp_carrier.state.value
                    except Exception:  # noqa: BLE001
                        _dp_state_val = None
                    _pre_dp_set = set(self._ev._paused_by_dp)  # noqa: SLF001
                    try:
                        self._ev.attach_coord(self)
                    except Exception:  # noqa: BLE001
                        pass
                    excess_actions = self._ev.determine_excess_solar_actions(
                        soc, remaining, period,
                        soc_threshold=excess_solar_soc_tick,
                        kwh_threshold=self._excess_solar_kwh,
                        dp_carrier_state=_dp_state_val,
                    )
                    for action_spec in excess_actions:
                        await self._execute_service_action(action_spec)
                    # Post-yield bookkeeping (persist + orphan-floor
                    # collapse). Extracted so a bind-holder test can
                    # drive it against the REAL production source
                    # (framing C — test authority).
                    self._post_excess_solar_bookkeeping(_pre_dp_set)

                # v4.0.18: EV grid import cap
                if self._grid_import_cap_enabled:
                    # v4.5.0 unit-consistency: net_power_w normalizes
                    # firmware kW/W variants before the /1000 → kW step.
                    net_kw = (self._battery.net_power_w or 0) / 1000.0
                    grid_cap_actions = self._ev.determine_grid_cap_actions(
                        net_power_kw=net_kw,
                        grid_cap_kw=self._grid_import_cap_kw,
                        hysteresis_kw=DEFAULT_GRID_IMPORT_CAP_HYSTERESIS_KW,
                    )
                    for action_spec in grid_cap_actions:
                        await self._execute_service_action(action_spec)
                else:
                    # D1 (INV-D1-RELEASE): release-only path runs
                    # unconditionally when the owning toggle is OFF so
                    # `_paused_by_grid_cap` cannot hold a device beyond
                    # the tick after grid-cap is disabled. Natural
                    # re-latch on toggle re-enable — the gated branch
                    # above re-populates from live inputs on the next
                    # decision cycle.
                    for action_spec in self._ev.release_all_grid_cap():
                        await self._execute_service_action(action_spec)

                # v4.2.17: EV battery drain protection
                # v4.3.4 fix: pass battery_power_w (unit-normalized to W),
                # not battery_power (which is whatever the entity reports —
                # kW on newer Envoy installs, W on older ones). The drain
                # rule's `< -100` threshold is in W; passing kW broke the
                # comparison and silently disabled the protection.
                #
                # v4.7.6 D1: reserve_soc threaded through for the refined
                # `battery_out_of_capacity` resume gate.
                #
                # evse-offpeak-fill-release D2: compute a TIME-anchored
                # "solar actively replenishing" flag for the high-SOC release
                # gate. Daytime-true / night-~0: the time-windowed expected
                # solar surplus (daylight-overlap pro-rated; ~0 at night) OR a
                # live charging battery (`battery_power_w > +100W`). NEVER raw
                # `solcast_remaining` (high all night = the original bug). At
                # night/no-solar this is False → only reserve-gated release →
                # the EV charges from guaranteed grid, not battery discharge.
                from .energy_const import (
                    DEFAULT_EV_SOLAR_REPLENISH_SURPLUS_PCT,
                )
                _now_phase = dt_util.now()
                try:
                    _surplus_pct = self._battery.expected_solar_surplus_now_pct(
                        _now_phase,
                    )
                except Exception:  # noqa: BLE001
                    _surplus_pct = 0.0
                _bat_pw = self._battery.battery_power_w
                solar_replenishing = (
                    _surplus_pct > DEFAULT_EV_SOLAR_REPLENISH_SURPLUS_PCT
                    or (_bat_pw is not None and _bat_pw > 100)
                )
                # EV charge-start dead-band fix D1 (+ fix-up A/B/D):
                # Compose the release floor from the battery emitter's
                # AUTHORITATIVE last commanded reserve — captures inclement
                # partial_hold + arbitrage/attain parks that a parallel
                # `current_offpeak_drain_target()` re-derivation is blind to.
                # And gate the F substitution + release-side sticky on
                # `off_peak` — outside off_peak the battery legitimately
                # discharges deep and the drain pause is the only backstop.
                # `_compose_release_floor` is the single-source composition
                # helper the mutation-anchored tests drive (Fix 5).
                from .energy_battery import compose_release_floor as _crf
                _release_floor, _is_offpeak = _crf(self._battery, period)
                # evse-charge-onset cycle — dp_forcing threads the DP
                # MUST_START_FORCED signal through so the DP timer fire
                # overrides the onset hold (a plane already flying beats
                # a scheduled departure).
                from .energy_drain_precedence import DPState as _DPState_gate
                _dp_forcing = (
                    self._dp_carrier is not None
                    and getattr(self._dp_carrier, "state", None)
                    == _DPState_gate.MUST_START_FORCED
                )
                _now = dt_util.now()
                # evse-charge-onset §10 — publish the daytime-solar
                # discriminator so the gate-open binary sensor's
                # `soc_recovered_active` attribute has a real value.
                # Attribute-only signal (informational; NEVER a trust-
                # decision input); mirrors the EV-side controller's
                # own recompute inside determine_battery_drain_actions.
                try:
                    # EC-SOC-LADDER-XVALIDATE-1 D2: read tick snapshot.
                    _soc_thr = int(ev_battery_drain_soc_tick)
                    self._last_soc_recovered = bool(
                        solar_replenishing
                        and self._battery.battery_soc is not None
                        and self._battery.battery_soc >= _soc_thr + 5
                    )
                except Exception:  # noqa: BLE001
                    self._last_soc_recovered = None
                # ENVOY-PRODUCTION-STALE-1 D4-D-1 (clean-core fix-up 3):
                # snapshot the fresh battery_power_w read ONCE and pass
                # `battery_power_unknown=(_bp is None)` so the drain
                # function's `battery_ok` HOLDS existing pauses when the
                # CT is stale. Release arms (daytime_release,
                # dp_forcing/must_start_by inside overnight_release when
                # `battery_out_of_capacity` fires) still evaluate on
                # their own conditions.
                _bp = self._battery.battery_power_w
                drain_actions = self._ev.determine_battery_drain_actions(
                    battery_power_w=_bp,
                    battery_soc=self._battery.battery_soc,
                    # EC-SOC-LADDER-XVALIDATE-1 D2: read tick snapshot.
                    soc_threshold=ev_battery_drain_soc_tick,
                    reserve_soc=_release_floor,
                    solar_replenishing=solar_replenishing,
                    is_offpeak=_is_offpeak,
                    dp_forcing=_dp_forcing,
                    now_local=_now,
                    # Rev 6 D-C — self-contained must-start-by backstop.
                    # `_dp_must_start_by_min` is the live-tunable HH:MM as
                    # minutes-past-midnight (default 180 = 03:00), already
                    # seeded/managed by the DP knob. Passing it lets the
                    # onset gate compute a HARD 03:00 release inside the
                    # hold window — independent of DP participation.
                    must_start_by_min=self._dp_must_start_by_min,
                    battery_power_unknown=(_bp is None),
                )
                for action_spec in drain_actions:
                    await self._execute_service_action(action_spec)

                # v4.7.6 D2: EV fill-priority pause (gated by excess_solar
                # switch — same toggle controls both turn-ON and pause sides).
                if self._excess_solar_enabled:
                    from .energy_const import DEFAULT_FILL_PRIORITY_SAFETY_MARGIN_KWH
                    # evse-offpeak-fill-release D1: TIME-anchored day/night
                    # phase. `peak_ahead` = is a real peak still ahead before
                    # the next off_peak (midnight-safe, season-aware). Drives
                    # the mid_peak hold-vs-release; off_peak/peak release
                    # unconditionally inside the pool method. NONE solar input
                    # to the phase decision — cloud-proof.
                    try:
                        # A-L1: must yield None (not False) when no TOU engine,
                        # so the pool keeps its legacy always-hold for mid_peak
                        # instead of flipping to release. `is False` in the pool
                        # gate only releases on a genuine "no peak ahead".
                        peak_ahead = (
                            self._tou.peak_ahead_before_offpeak(_now_phase)
                            if self._tou is not None
                            else None
                        )
                    except Exception:  # noqa: BLE001
                        peak_ahead = None
                    # fill-priority-daylight-restoration D1: compute TIME-
                    # anchored daylight bool from the battery's civil
                    # sunrise/sunset primitive (energy_battery._daylight_bounds;
                    # sun.sun-backed with a conservative 07:00/19:00 fallback
                    # envelope). Never PV. A sun.sun OUTAGE does NOT reach the
                    # `except` here — `_daylight_bounds` internally substitutes
                    # the fallback envelope and returns concrete datetimes; that
                    # IS the sun-loss behavior. `is_daylight = None` occurs only
                    # on a genuine exception (helper raises), in which case the
                    # pool preserves v5.5.5 off_peak-inert (cross-midnight
                    # release path unchanged).
                    try:
                        _sr, _ss = self._battery._daylight_bounds(_now_phase)
                        is_daylight = (
                            _sr is not None
                            and _ss is not None
                            and _sr <= _now_phase < _ss
                        )
                    except Exception:  # noqa: BLE001
                        is_daylight = None
                    # v4.7.6 fix-up B-M3: pass tick-snapshot, not live attr.
                    fp_actions = self._ev.determine_fill_priority_actions(
                        soc=self._battery.battery_soc,
                        remaining_forecast_kwh=self._battery.solcast_remaining,
                        tou_period=period,
                        soc_threshold=fill_priority_soc_tick,
                        excess_solar_kwh_threshold=self._excess_solar_kwh,
                        safety_margin_kwh=DEFAULT_FILL_PRIORITY_SAFETY_MARGIN_KWH,
                        peak_ahead=peak_ahead,
                        is_daylight=is_daylight,
                    )
                    for action_spec in fp_actions:
                        await self._execute_service_action(action_spec)
                    # v4.7.6 D4: NM trip on rising edge — first fill-priority
                    # pause per day. Gated by observation mode (Bug Class #23).
                    # v4.7.6 fix-up B-M3: pass tick-snapshot for the NM
                    # message so it agrees with the threshold used above.
                    await self._check_fill_priority_nm_trip(
                        fill_priority_soc_tick=fill_priority_soc_tick,
                    )
                else:
                    # D1 (INV-D1-RELEASE): release-only path for the
                    # EV fill-priority owner set. Runs unconditionally
                    # when excess-solar toggle is OFF so a device that
                    # was fill-priority-paused before the flip drains
                    # membership within one cycle.
                    for action_spec in self._ev.release_all_fill_priority():
                        await self._execute_service_action(action_spec)

                # v4.2.19: EVSE power sensor health check
                evse_alerts = self._ev.check_power_sensor_health()
                for alert in evse_alerts:
                    await self._send_nm_alert(
                        title=f"EVSE Power Sensor Unavailable: {alert['evse_id']}",
                        message=alert["message"],
                        severity="high",
                        hazard_type="evse_sensor_offline",
                        location=alert["evse_id"],
                    )

                # E2: Smart plug control
                # v4.7.6 D6.1: gate L1 plug TOU under the same EVSE TOU
                # Management toggle as L2 EVSEs. L1 plugs are peer "small
                # EVSE" devices per the v4.7.6 user decision.
                # D4 (2026-07-13 operator addition): plug determine_actions
                # now also runs the off_peak ensure-on branch (parity with
                # EVSE). Force-charge is threaded from EVPool so the plug
                # tier respects the same admin override.
                if self._ev_tou_enabled:
                    _fc_active = self._ev._is_force_charge_active()  # noqa: SLF001
                    # Fix 6d (A-LOW-1): thread `grid_charge_on` for L1
                    # parity with EVSE breaker-safety cede. Uses the same
                    # `grid_charge_intent` computed for the EVSE branch
                    # above so L1/L2 cede on the exact same signal.
                    plug_actions = self._smart_plugs.determine_actions(
                        period,
                        force_charge_active=_fc_active,
                        # EC leftovers D4: rank the period (plug tier has no
                        # coord ref).
                        tou_engine=self._tou,
                        grid_charge_on=bool(grid_charge_intent),
                        # v3 (funnel) — thread must-start-by so plug
                        # onset funnel has the backstop (plug tier has
                        # no DP participation; this is its only escape).
                        must_start_by_min=self._dp_must_start_by_min,
                    )
                    for action_spec in plug_actions:
                        await self._execute_service_action(action_spec)
                else:
                    # D1 mirror (INV-D1-RELEASE): release-only path for
                    # the plug TOU owner set. Runs unconditionally when
                    # the EV TOU toggle is OFF so a plug paused before
                    # the flip drains membership within one cycle.
                    for action_spec in self._smart_plugs.release_all_tou(
                        grid_charge_on=bool(grid_charge_intent),
                    ):
                        await self._execute_service_action(action_spec)

                # v4.2.21: Smart plug battery drain protection
                # v4.3.4 fix: same kW/W unit fix as EV drain above.
                # v4.7.6 D1 mirror: reserve_soc threaded through.
                # v4.7.6 fix-up A-H1: propagate Force-Charge state from EVPool
                # so plug pause rules respect the same admin override.
                force_charge_active = self._ev._is_force_charge_active()
                # EV charge-start dead-band fix D2: L1/L2 parity — thread
                # the same effective release floor F used for the EV path
                # above, AND the `solar_replenishing` flag the EV path
                # already computes (the pre-existing plug-path gap: this
                # kwarg previously defaulted to False, so the plug's
                # `soc_recovered` gate could never fire and release was
                # reserve-only).
                # evse-charge-onset cycle mirror — same dp_forcing + now.
                from .energy_drain_precedence import DPState as _DPState_gate2
                _dp_forcing_plug = (
                    self._dp_carrier is not None
                    and getattr(self._dp_carrier, "state", None)
                    == _DPState_gate2.MUST_START_FORCED
                )
                _now_plug = dt_util.now()
                # ENVOY-PRODUCTION-STALE-1 D4-D-2 (clean-core fix-up 3):
                # mirror of D4-D-1 for the plug drain call. Snapshot the
                # fresh battery_power_w read ONCE and pass
                # `battery_power_unknown=(_bp_plug is None)` so plug
                # pauses HOLD across a blind CT.
                _bp_plug = self._battery.battery_power_w
                plug_drain_actions = self._smart_plugs.determine_battery_drain_actions(
                    battery_power_w=_bp_plug,
                    battery_soc=self._battery.battery_soc,
                    # EC-SOC-LADDER-XVALIDATE-1 D2: read tick snapshot.
                    soc_threshold=ev_battery_drain_soc_tick,
                    reserve_soc=_release_floor,
                    force_charge_active=force_charge_active,
                    solar_replenishing=solar_replenishing,
                    is_offpeak=_is_offpeak,
                    dp_forcing=_dp_forcing_plug,
                    now_local=_now_plug,
                    # Rev 6 D-C — LOAD-BEARING for the plug tier: L1 has
                    # NO DP participation, so `must_start_by_min` is the
                    # ONLY hard release the operator's L1 charger gets
                    # (plug-tier `socket_1`/`_2` on the Moes multi-plug).
                    must_start_by_min=self._dp_must_start_by_min,
                    battery_power_unknown=(_bp_plug is None),
                    # Review-D M1: L1 cedes on the exact L2 signal.
                    grid_charge_on=bool(grid_charge_intent),
                )
                for action_spec in plug_drain_actions:
                    await self._execute_service_action(action_spec)

                # v4.7.6 D2 mirror: L1 plug fill-priority pause
                if self._excess_solar_enabled:
                    from .energy_const import DEFAULT_FILL_PRIORITY_SAFETY_MARGIN_KWH
                    # v4.7.6 fix-up B-M3: same tick-snapshot used for L2 EV
                    # so L2 and L1 evaluate against the same threshold.
                    plug_fp_actions = self._smart_plugs.determine_fill_priority_actions(
                        soc=self._battery.battery_soc,
                        remaining_forecast_kwh=self._battery.solcast_remaining,
                        tou_period=period,
                        soc_threshold=fill_priority_soc_tick,
                        excess_solar_kwh_threshold=self._excess_solar_kwh,
                        safety_margin_kwh=DEFAULT_FILL_PRIORITY_SAFETY_MARGIN_KWH,
                        force_charge_active=force_charge_active,
                        peak_ahead=peak_ahead,
                        is_daylight=is_daylight,
                        # v3 fix-up D-HIGH-2 — plug FP has no coord ref;
                        # thread must_start_by_min for the onset funnel.
                        must_start_by_min=self._dp_must_start_by_min,
                        # Review-D M1: L1 cedes on the exact L2 signal.
                        grid_charge_on=bool(grid_charge_intent),
                    )
                    for action_spec in plug_fp_actions:
                        await self._execute_service_action(action_spec)
                else:
                    # D1 mirror (INV-D1-RELEASE): release-only path for
                    # the plug fill-priority owner set. Runs
                    # unconditionally when excess-solar toggle is OFF.
                    for action_spec in self._smart_plugs.release_all_fill_priority(
                        grid_charge_on=bool(grid_charge_intent),
                    ):
                        await self._execute_service_action(action_spec)
            else:
                # EV-FILL-PRIORITY-SOC-CHATTER-1 D6: observation mode skips
                # the whole FP block, so the inert (D1) and below-floor (D5)
                # discharges never run. Clear both re-pause latches every
                # observation tick so none survives the mode exit (the first
                # post-exit pause is the legacy edge). No dispatch here.
                self._ev._recently_released_by_fill_priority.clear()
                self._smart_plugs._recently_released_by_fill_priority.clear()

            # E3: Circuit anomaly checks
            circuit_anomalies = self._circuits.check_anomalies()
            for anomaly in circuit_anomalies:
                anomaly_type = anomaly.get("type", "tripped_breaker")
                # v3.16: Tripped breaker alerts are HIGH, not CRITICAL.
                # CRITICAL bypasses all NM filters including the kill switch.
                # Only generator alerts (power outage) warrant CRITICAL.
                if anomaly_type == "tripped_breaker":
                    sev = "high"
                    title = f"Tripped Breaker: {anomaly.get('circuit', 'Unknown')}"
                    msg = (
                        f"Possible tripped breaker on {anomaly.get('circuit')} "
                        f"({anomaly.get('panel')} panel) — zero power for "
                        f"{anomaly.get('zero_duration_seconds', 0)}s"
                    )
                else:
                    sev = "medium"
                    title = f"Circuit Anomaly: {anomaly.get('circuit', 'Unknown')}"
                    msg = (
                        f"Unusual consumption on {anomaly.get('circuit')} "
                        f"({anomaly.get('panel')} panel) — {anomaly.get('power', 0):.0f}W "
                        f"(z={anomaly.get('z_score', 0):.1f}, "
                        f"baseline={anomaly.get('baseline_mean', 0):.0f}W)"
                    )
                # NM Cycle A (2026-07-20) A1: route tripped_breaker to
                # anomaly-event stream only (see _emit_circuit_anomaly_event
                # below); skip NM page unless operator explicitly re-enables.
                # Non-tripped_breaker (z-score) anomalies still page at MEDIUM.
                from ..const import (
                    CONF_TRIPPED_BREAKER_ROUTE_NM,
                    DEFAULT_TRIPPED_BREAKER_ROUTE_NM,
                )
                from ._nm_cycle_a import nm_cycle_a_knob
                route_nm = nm_cycle_a_knob(
                    self.hass,
                    CONF_TRIPPED_BREAKER_ROUTE_NM,
                    DEFAULT_TRIPPED_BREAKER_ROUTE_NM,
                )
                if anomaly_type != "tripped_breaker" or route_nm:
                    await self._send_nm_alert(
                        title=title,
                        message=msg,
                        severity=sev,
                        hazard_type="circuit_anomaly",
                        location=anomaly.get("circuit", ""),
                    )
                else:
                    _LOGGER.info(
                        "Tripped breaker (NM-suppressed, anomaly-event only): %s",
                        msg,
                    )
                # v4.6.3 D4/D11/D12: Emit canonical AnomalyEvent for circuit
                # anomalies alongside existing SIGNAL_SAFETY_HAZARD dispatch.
                await self._emit_circuit_anomaly_event(anomaly)

            # E3: Generator alerts
            await self._dispatch_generator_alerts()

            # E4: Cost accumulation
            self._billing.accumulate()

            # Energy Savings Unification (cycle #7): peak-avoidance accumulator.
            # Runs adjacent to billing but never inside CostTracker so a fault
            # here cannot corrupt cost_today / cost_this_cycle. See
            # PLANNING_energy_savings_unification.md §D1 RE-SITE.
            try:
                await self._accumulate_peak_avoidance(period, season)
            except Exception:  # noqa: BLE001
                _LOGGER.warning(
                    "Peak-avoidance accumulation skipped this tick "
                    "(cost accounting unaffected)",
                    exc_info=True,
                )

            # E5: Daily prediction (generates once per day, no-ops after)
            self._predictor.generate_prediction()

            # E5: Sunrise refresh (re-predict with fresh Solcast after sunrise)
            self._predictor.refresh_at_sunrise()

            # v4.1.1 B4 L2: Update room power profiles from room coordinator data
            self._update_power_profiles()

            # E6: Fetch forecast temps (async service call, cached for property)
            await self._update_forecast_temps()

            # E6: Load shedding evaluation (before constraint so shed level is current)
            if not self._observation_mode:
                self._update_load_shedding(period)

            # Persist peak import history hourly (independent of observation mode)
            from homeassistant.util import dt as dt_util
            current_hour = dt_util.now().hour
            if (
                self._peak_import_dirty
                and current_hour != self._last_peak_save_hour
                and self._peak_import_history
            ):
                self._last_peak_save_hour = current_hour
                self._peak_import_dirty = False
                await self._save_peak_import_history()

            # v4.1.1 B4 L2: Persist power profiles hourly
            if current_hour != getattr(self, "_last_profile_save_hour", -1):
                self._last_profile_save_hour = current_hour
                await self._save_power_profiles()

            # v4.7.1 Cycle B: Dynamic Preset Override Source evaluation
            # Runs after forecast update (needs WPM cached forecast).
            # Gated by observation_mode on the actuation side (Bug #23 — eval always runs).
            await self._async_evaluate_dynamic_presets()

            # E6: HVAC constraint determination
            self._update_hvac_constraint(period)

            # E6: Energy situation assessment
            self._update_energy_situation(period)

            # Envoy availability tracking
            self._track_envoy_availability(decision)

            # Cross-check consumption tracking (hourly, when data available)
            self._crosscheck_consumption()

            # v3.11.0 D1/D2: Log energy history + external conditions every 3rd cycle (~15min)
            # v3.15.0: Also saves envoy cache + midnight snapshot (serialized)
            self._cycle_count += 1
            if self._cycle_count % 3 == 0:
                # Serialize DB writes to avoid SQLite contention
                self.hass.async_create_task(
                    self._periodic_db_writes(decision)
                )

            # v5.15.x D1.5 — reversion sweep. READ-ONLY (W-6). Detects
            # shape-(c) silent revert (operator flipped switch in app).
            try:
                verifier = getattr(self, "_write_verifier", None)
                if verifier is not None:
                    await verifier.reversion_sweep()
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "reversion sweep failed (swallowed)", exc_info=True,
                )

            # Notify energy sensors to refresh
            from homeassistant.helpers.dispatcher import dispatcher_send as _send
            from .signals import SIGNAL_ENERGY_ENTITIES_UPDATE
            _send(self.hass, SIGNAL_ENERGY_ENTITIES_UPDATE)

            _LOGGER.debug(
                "Energy cycle: period=%s, battery=%s (%s), soc=%s%%, pool=%s, envoy=%s",
                period,
                decision["mode"],
                decision["reason"],
                decision.get("soc"),
                self._pool.state,
                "ok" if decision.get("envoy_available", True) else "OFFLINE",
            )
        except Exception:
            _LOGGER.exception("Error in energy decision cycle")

    async def _evaluate_battery(self) -> list[CoordinatorAction]:
        """Evaluate battery strategy and return actions."""
        period = self._tou.get_current_period()
        season = self._tou.get_season()
        from homeassistant.util import dt as dt_util
        decision = self._battery.determine_mode(period, season, now=dt_util.now())

        # C1 fix: Apply EVSE battery hold in evaluate path too (not just timer path)
        #
        # Session B2b-iii call-site audit — this second `_apply_evse_battery_hold`
        # call site (`_evaluate_battery`) is NOT diagnostic-only. It is
        # invoked from `evaluate()` on TOU-period transitions (energy.py:1118)
        # and its output feeds `CoordinatorAction`s dispatched to hardware
        # (energy.py:4519-4529 below). Symmetric DP wiring is inherent:
        # `_apply_evse_battery_hold` reads `self._dp_decision_soc` internally
        # in BOTH the update-in-place leg (energy.py:3224) and the append leg
        # (energy.py:3320), so any DP-elevated floor is composed here for
        # free — no additional wiring required. Evidence of consumption:
        # `evaluate()` returns actions to `CoordinatorManager._run_all_evaluations`
        # which dispatches them via the standard action pipeline.
        if self._is_any_evse_charging():
            if not self._evse_battery_hold_active:
                soc = decision.get("soc")
                self._evse_hold_soc = int(soc) if soc is not None else None
            decision = self._apply_evse_battery_hold(decision)
            self._evse_battery_hold_active = True
        else:
            self._evse_battery_hold_active = False
            self._evse_hold_soc = None
        decision["evse_battery_hold"] = self._evse_battery_hold_active

        self._last_battery_decision = decision

        actions: list[CoordinatorAction] = []
        # Review A M1: this manager path dispatches CFG writes outside the
        # tick tap — stamp the intent ledger here too (fail-closed D2b).
        from .energy_const import DEFAULT_CHARGE_FROM_GRID_ENTITY as _cfg_def
        try:
            _cfg_eid = self._battery._get_entity(  # noqa: SLF001
                "charge_from_grid", _cfg_def, role="write",
            )
        except Exception:  # noqa: BLE001
            _cfg_eid = None
        # EC-RESERVE-WRITE-GOVERNOR-1 (C2): this path hands the reserve
        # write to CoordinatorManager and never reaches `_tap_write_verifier`,
        # so the reserve_write row is written here with status DEFERRED (the
        # CM executes later; its outcome is unseen — plan §2 known limits).
        from .energy_const import DEFAULT_RESERVE_SOC_ENTITY as _res_def
        try:
            _res_eid = self._battery._get_entity(  # noqa: SLF001
                "reserve_soc_number", _res_def, role="write",
            )
        except Exception:  # noqa: BLE001
            _res_eid = None
        for action_spec in decision.get("actions", []):
            target = action_spec.get("target", "")
            service = action_spec.get("service", "")
            data = action_spec.get("data", {})
            if (
                _cfg_eid
                and target == _cfg_eid
                and service in ("switch.turn_on", "switch.turn_off")
            ):
                self._stamp_cfg_ledger(
                    service == "switch.turn_on", dt_util.utcnow(),
                )
            if (
                _res_eid
                and target == _res_eid
                and service == "number.set_value"
            ):
                try:
                    _pre_state = self._battery._get_state_float(target)  # noqa: SLF001
                except Exception:  # noqa: BLE001
                    _pre_state = None
                self._record_reserve_dispatch(
                    status=WriteStatus.DEFERRED, path="evaluate",
                    target=target, value=data.get("value"),
                    reason=decision.get("reason"), pre_state=_pre_state,
                )

            if "entity_id" not in data and target:
                data = {**data, "entity_id": target}

            actions.append(
                ServiceCallAction(
                    coordinator_id="energy",
                    target_device=target,
                    severity=Severity.MEDIUM,
                    confidence=0.9,
                    description=f"Battery: {decision['reason']}",
                    service=service,
                    service_data=data,
                )
            )

        return actions

    async def _execute_breaker_safe_dispatch(
        self,
        decision: dict[str, Any],
        period: str,
        soc_untrusted: bool = False,
    ) -> tuple[str | None, bool, bool]:
        """Dispatch battery decision actions under the breaker-safety invariant.

        Fix-up B-CRIT-1 / B-CRIT-2 / B-HIGH-1 — BREAKER-SAFETY CHOKEPOINT.

        Physical invariant: a full ~20 kW Enphase grid charge + a
        charging EV (7.4 kW) + base (~5 kW) ≈ 134 A on the main breaker
        → trip risk. Therefore the bidirectional invariant:
          (1) NO ``charge_from_grid=True`` may be DISPATCHED on this
              tick until every EV is commanded paused (label="breaker")
              EARLIER in the same tick's dispatch sequence.
          (2) NO EV may be commanded ON while ``charge_from_grid`` is
              commanded OR ON in hardware (resume-side guard: lives in
              ``EVChargerController.determine_actions`` and
              ``.determine_arbitrage_actions`` via ``grid_charge_on``).

        Grid-charge intent is detected via ``decision["charge_from_grid"]``
        — set by ``BatteryStrategy._result()`` — which is phase-label-
        INDEPENDENT. This covers ALL grid-charge producers in one place:
        arbitrage CHARGE (rung-2), v5.3.8 ATTAIN (B-CRIT-2 was that the
        phase-label-based pause trigger excluded ATTAIN — fixed here),
        and any future rungs. Additionally we OR in a live-switch read
        of ``charge_from_grid`` so reboot-mid-charge cannot resume EVs
        before the decision catches up (B-HIGH-1).

        Returns:
            (pause_reason, pause_requested, grid_charge_intent) — passed
            to downstream call sites (TOU ensure-on, release path) so
            they observe the same grid-charge posture this tick.
        """
        from .energy_battery import ARBITRAGE_PHASE_CHARGE
        from .energy_const import DEFAULT_CHARGE_FROM_GRID_ENTITY

        decision_grid_charge = bool(decision.get("charge_from_grid", False))
        # Hardware-derived posture (B-HIGH-1 + Pass-2 P2-HIGH-1):
        # read the LIVE charge_from_grid switch. If it is ON regardless
        # of what the decision intends, the resume-side guards must
        # still hold EVs off (mirrors v5.3.8 attain's reboot-recovery
        # posture). A stale RAM flag is not authoritative.
        #
        # Pass-2 P2-HIGH-1 — FAIL CLOSED on Envoy blip + last-known-good
        # latch. The Envoy-unavailable decision shape at
        # energy_battery.py:~2405 omits `charge_from_grid` (defaults
        # False) and the live switch reads `unavailable`/`unknown` in
        # the SAME outage — both legs go False while the panel may
        # physically still be pulling 20 kW. Treat
        # `unavailable`/`unknown`/None reads as breaker-ON if we had a
        # prior on-tick (last-known-good latch, mirroring the capacity
        # LKG cache the prior fix-up added). On a clean read, update
        # the LKG.
        live_grid_charge_on = False
        _unknown_forced = False
        try:
            # H1 (2026-07-13): LKG blip-latch is a COMMAND-state read
            # (does URA think the switch is ON right now?) — resolve to
            # the same leg the write dispatched to (W-5 coherence).
            eid = self._battery._get_entity(
                "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                role="write",
            )
            if eid:
                st = self.hass.states.get(eid)
                if st is None:
                    # No state object — treat as blip; fail closed if
                    # we ever saw it ON before, OR (D2b) URA's own last
                    # command turned it ON (unknown != off).
                    if (
                        getattr(self, "_last_known_grid_charge_on", False)
                        or self._cfg_ledger_says_on()
                    ):
                        live_grid_charge_on = True
                        _unknown_forced = True
                elif st.state == "on":
                    live_grid_charge_on = True
                    self._last_known_grid_charge_on = True
                elif st.state == "off":
                    live_grid_charge_on = False
                    self._last_known_grid_charge_on = False
                    # D2b (plan review #1 C1-2): an explicit `off` read is
                    # believed AND discounts any older ON ledger entry
                    # (manual stop leaves the ledger True forever).
                    # Review A M2 / D-MED-1: only a FRESH read discounts the
                    # ledger; a stale cached `off` must not clear it.
                    if self._cfg_off_read_fresh(eid):
                        self._last_cfg_off_read_at = _dt_util_utcnow()
                else:
                    # `unavailable`/`unknown`/anything else: FAIL CLOSED
                    # if last-known-good was ON, OR (D2b) the command
                    # ledger says ON. A transient blip during an actual
                    # grid charge must NOT release the resume guards.
                    if (
                        getattr(self, "_last_known_grid_charge_on", False)
                        or self._cfg_ledger_says_on()
                    ):
                        live_grid_charge_on = True
                        _unknown_forced = True
                        _LOGGER.info(
                            "Energy: charge_from_grid read '%s' (blip) — "
                            "treating as ON (last-known-good latch / "
                            "command ledger) for breaker-safety",
                            st.state,
                        )
        except Exception:  # noqa: BLE001 — defensive: registry blip
            # Registry blip == blip; fail closed on LKG or (D2b) ledger.
            try:
                _ledger_on = self._cfg_ledger_says_on()
            except Exception:  # noqa: BLE001
                _ledger_on = False
            if getattr(self, "_last_known_grid_charge_on", False) or _ledger_on:
                live_grid_charge_on = True
                _unknown_forced = True
        grid_charge_intent = decision_grid_charge or live_grid_charge_on
        # R2-8 — discharge for the D2b suppression: page the operator when
        # the unknown-leg path has forced breaker intent for >= the D4
        # dwell during off_peak with an EVSE held. No time-bound loosening.
        try:
            self._note_cfg_unknown_forced(
                _unknown_forced and not decision_grid_charge, period,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("R2-8 page tracking failed (swallowed)", exc_info=True)

        arb_intent = getattr(self._battery, "_arbitrage_intent", None)
        arbitrage_charging_phase = (
            decision.get("arbitrage_phase") == ARBITRAGE_PHASE_CHARGE
        )
        # Grid-charge intent ALWAYS implies "breaker" regardless of
        # phase label — what threatens the panel is the 20 kW pull,
        # not the strategy's name for the operation.
        if grid_charge_intent:
            pause_reason: str | None = "breaker"
        elif arbitrage_charging_phase:
            # Defensive: future code path emits CHARGE phase without
            # setting charge_from_grid=True. Still pause for breaker.
            pause_reason = "breaker"
        elif arb_intent == "redirect":
            pause_reason = "redirect"
        else:
            pause_reason = None
        pause_requested = pause_reason is not None

        # ORDERING — the invariant. If a breaker-class pause is
        # requested, DISPATCH the EV-pause actions BEFORE dispatching
        # the battery decision actions (which may include
        # `switch.turn_on` for the charge_from_grid switch). Tests
        # `test_breaker_pause_ordering_*` pin this.
        if pause_reason == "breaker":
            breaker_actions = self._ev.determine_arbitrage_actions(
                arbitrage_charging=True,
                tou_period=period,
                pause_reason="breaker",
                soc_untrusted=soc_untrusted,
            )
            for action_spec in breaker_actions:
                await self._execute_service_action(action_spec)

        # Now dispatch the battery decision actions (may turn ON the
        # charge_from_grid switch — safe because EVs are already
        # commanded paused above).
        # EC-RESERVE-WRITE-GOVERNOR-1 (C1 pre_state): resolve the reserve
        # write-leg entity ONCE so the pre-write hardware state can be read
        # BEFORE each reserve dispatch (the tap runs after the service call,
        # when the state may already reflect the write). Pure read; any
        # failure degrades to `None` = "write the row".
        try:
            from .energy_const import DEFAULT_RESERVE_SOC_ENTITY as _res_def
            _res_eid = self._battery._get_entity(  # noqa: SLF001
                "reserve_soc_number", _res_def, role="write",
            )
        except Exception:  # noqa: BLE001
            _res_eid = None
        for action_spec in decision.get("actions", []):
            _pre_state: float | None = None
            if _res_eid and action_spec.get("target") == _res_eid:
                try:
                    _pre_state = self._battery._get_state_float(_res_eid)  # noqa: SLF001
                except Exception:  # noqa: BLE001
                    _pre_state = None
            _dispatch_result = await self._execute_service_action(action_spec)
            # v5.15.x D1.3 — write-verification tap. READ-ONLY (W-6).
            # B2: the dispatch outcome is threaded so a RAISED write is
            # recorded (`dispatch_failed` + anomaly + NM), not silently
            # stamped as if it landed.
            try:
                await self._tap_write_verifier(
                    action_spec, decision, dispatch_result=_dispatch_result,
                    pre_state=_pre_state,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("write_verifier tap failed (swallowed)", exc_info=True)

        return pause_reason, pause_requested, grid_charge_intent

    async def _dispatch_post_decision_tou_and_arbitrage(
        self,
        period: str,
        pause_reason: str | None,
        pause_requested: bool,
        grid_charge_intent: bool,
        soc_untrusted: bool = False,
    ) -> None:
        """Post-decision TOU + arbitrage release dispatch.

        EC-DEGRADED-DATA-POLICY-1 D2a: ``soc_untrusted`` is the tick-start
        capture from the decision cycle (never re-derived here); it gates
        the arbitrage release independently of ``_ev_tou_enabled``.

        Pass-2 fix-up — restores the pool TOU + EV TOU dispatch calls
        that the prior chokepoint refactor collateral-deleted, and
        wires leg-2 of the bidirectional breaker invariant (the
        `grid_charge_on` kwarg threaded into `EVChargerController
        .determine_actions`).

        Ordering recap (per the breaker invariant):
          1. breaker EV-pause  (inside `_execute_breaker_safe_dispatch`,
             pre-decision)
          2. decision["actions"]  (`charge_from_grid` switch.turn_on)
          3. EV/pool TOU determine_actions  (here — ensure-on
             suppressed when grid_charge_intent=True)
          4. arbitrage release / non-breaker pause  (here — `breaker`
             label already dispatched pre-decision, so skip to avoid
             double-dispatch)
        """
        # E2: Pool optimization (TOU pool-speed reduce/restore).
        pool_actions = self._pool.determine_actions(period)
        for action_spec in pool_actions:
            await self._execute_service_action(action_spec)

        # E2: EV charger control (TOU peak re-pause + v4.7.28 off-peak
        # ensure-on). Threaded `grid_charge_on` so the off-peak
        # ensure-on branch CANNOT turn an EV on while the battery is
        # grid-charging — leg-2 of the bidirectional breaker
        # invariant. Without this kwarg threaded live, the resume-side
        # guard added in the chokepoint refactor would be dead code.
        if self._ev_tou_enabled:
            # Blind-window guard: attach coord ref so `determine_actions`
            # can consult the guard predicates without a signature break
            # (spies/mocks in older tests take (period, grid_charge_on=)).
            try:
                self._ev.attach_coord(self)
            except Exception:  # noqa: BLE001
                pass
            ev_actions = self._ev.determine_actions(
                period, grid_charge_on=grid_charge_intent,
            )
            for action_spec in ev_actions:
                await self._execute_service_action(action_spec)
        else:
            # D1 (INV-D1-RELEASE): release-only path for `_paused_by_us`.
            # Runs unconditionally when the EV TOU toggle is OFF so an
            # EVSE paused before the flip drains membership within one
            # cycle. Cross-owner deferral inside `release_all_tou`
            # keeps stronger owners (drain/fill/grid-cap/arbitrage/
            # load-shed) in charge — TOU release must never override.
            release_actions = self._ev.release_all_tou()
            for action_spec in release_actions:
                await self._execute_service_action(action_spec)

        # Non-breaker arbitrage pause (rung-1 redirect) or release:
        # dispatch here. Breaker case was handled PRE-decision; we
        # still call the API on the release path so
        # `arbitrage_charging=False` can run its cleanup (label drop +
        # resume-policy eval).
        if pause_reason == "breaker":
            # Already dispatched pre-decision; skip to avoid
            # double-dispatch.
            return
        arb_actions = self._ev.determine_arbitrage_actions(
            arbitrage_charging=pause_requested,
            tou_period=period,
            pause_reason=pause_reason,
            grid_charge_on=grid_charge_intent,
            soc_untrusted=soc_untrusted,
            cfg_provably_off=(
                self._cfg_write_leg_provably_off() if soc_untrusted else False
            ),
        )
        for action_spec in arb_actions:
            await self._execute_service_action(action_spec)

    # ------------------------------------------------------------------
    # EC-DEGRADED-DATA-POLICY-1 Phase 1 — coordinator-side helpers.
    # ------------------------------------------------------------------
    def _soc_untrusted_from_battery(self) -> bool:
        """D2a verdict from THIS tick's captured tier. A real strategy
        always carries a str tag; a non-str (legacy stub) reads as trusted
        so stubs keep today's behaviour."""
        from .energy_battery import soc_tier_trusted
        tier = getattr(self._battery, "_tick_soc_source", None)
        if not isinstance(tier, str):
            return False
        return not soc_tier_trusted(tier)

    def _stamp_ev_start_soc_verdict(self, soc_untrusted: bool) -> None:
        """Stamp the tick's SOC-trust verdict on the L2 + L1 controllers
        (consumed verbatim by `_soc_untrusted_start_refused`). Entry-reset:
        written every tick, True or False."""
        v = bool(soc_untrusted)
        for ctl in (getattr(self, "_ev", None), getattr(self, "_smart_plugs", None)):
            if ctl is not None:
                try:
                    ctl._ev_start_soc_untrusted = v  # noqa: SLF001
                except Exception:  # noqa: BLE001
                    pass

    def _ev_start_hold_label(
        self, *, decision_grid_charge: bool = False, soc_untrusted: bool = False,
    ) -> str | None:
        """Review D D-HIGH-1 — the single EV-start gate for the drain-
        precedence release and the must-start-by release. Returns the hold
        label, or None when an EV may start.

        ``grid_charge_on`` when THIS tick's decision dispatches grid charging
        or `_cfg_breaker_blocks_ev_start()` (switch ON / stale-or-unknown
        with LKG or ledger ON). ``soc_untrusted`` only when
        ``EV_UNTRUSTED_SOC_START_REFUSAL_SCOPE == "all"`` (open operator
        ruling; default "arbitrage_release" keeps today's scope)."""
        if decision_grid_charge or self._cfg_breaker_blocks_ev_start():
            return "grid_charge_on"
        if soc_untrusted:
            from . import energy_const as _ec
            if getattr(
                _ec, "EV_UNTRUSTED_SOC_START_REFUSAL_SCOPE", "arbitrage_release",
            ) == "all":
                return "soc_untrusted"
        return None

    def _cfg_ledger_says_on(self) -> bool:
        """D2b ledger rule (C1-2): URA's last CFG command was ON and it is
        newer than the last explicit `off` read of the write leg."""
        b = getattr(self, "_battery", None)
        if b is None or getattr(b, "_last_charge_from_grid_command", None) is not True:
            return False
        off_at = getattr(self, "_last_cfg_off_read_at", None)
        if off_at is None:
            return True
        cmd_at = getattr(b, "_last_charge_from_grid_command_at", None)
        # Review A M1: a turn_on re-sent with the ledger already True does
        # not move `_at`; the per-dispatch stamp does. Use the newer.
        disp_at = getattr(self, "_last_cfg_on_dispatch_at", None)
        if disp_at is not None:
            try:
                if cmd_at is None or disp_at > cmd_at:
                    cmd_at = disp_at
            except TypeError:
                return True  # incomparable stamps -> fail closed
        if cmd_at is None:
            return False
        try:
            # `>=`: within one tick the chokepoint's off READ precedes the
            # dispatch, so an equal stamp means the command came after.
            return cmd_at >= off_at
        except TypeError:
            return True  # incomparable stamps -> fail closed

    def _cfg_write_leg_provably_off(self) -> bool:
        """D2a discharge predicate: CFG is PROVABLY off.

        Reads the WRITE leg only (R2-9: never the local Enpower read leg,
        a standing-on flag). True when the leg reads exactly ``off`` AND
        the command ledger is not True; also True when no write-leg entity
        resolves at all (C1-4: no CFG capability). A missing state object,
        ``unavailable``/``unknown`` or ``on`` -> False (keep holding).
        """
        from .energy_const import DEFAULT_CHARGE_FROM_GRID_ENTITY
        b = getattr(self, "_battery", None)
        if b is None:
            return False
        # D-MED-4 / Review B MED: same ledger rule as the breaker chokepoint
        # (`_cfg_ledger_says_on`): a FRESH `off` read newer than the last ON
        # command clears a stuck True ledger (a manual stop never advances
        # the ledger). Was: any ledger True → never provably off.
        if self._cfg_ledger_says_on():
            return False
        try:
            eid = b._get_entity(  # noqa: SLF001
                "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                role="write",
            )
        except Exception:  # noqa: BLE001
            return False
        if not eid:
            return True
        try:
            st = self.hass.states.get(eid)
        except Exception:  # noqa: BLE001
            return False
        # B5: a stale cloud `off` is not proof (unknown → keep holding).
        return (
            st is not None and st.state == "off"
            and self._cfg_off_read_fresh(eid)
        )

    def _cfg_off_read_fresh(self, eid: str | None) -> bool:
        """B5 (resilience A3): is an `off` read of the CFG write leg
        trustworthy? Only the CLOUD leg is polled settings data; when
        ``eid`` is the cloud write target, require the cloud settings
        readback (`_read_cloud_settings_max_age_s`) to be at most
        ``DEFAULT_CFG_OFF_READ_MAX_AGE_S`` old. None (no readable cloud
        setting) → not fresh. A non-cloud leg, or the knob ``<= 0`` →
        fresh (today's behaviour)."""
        from . import energy_const as _ec
        max_age = int(getattr(_ec, "DEFAULT_CFG_OFF_READ_MAX_AGE_S", 0))
        if max_age <= 0:
            return True
        b = getattr(self, "_battery", None)
        if b is None:
            return True
        try:
            cloud_eid = b._cloud_write_target("charge_from_grid")  # noqa: SLF001
        except Exception:  # noqa: BLE001
            cloud_eid = None
        if not eid or eid != cloud_eid:
            return True
        # Review A M3: prefer the integration's own last-NON-stale-success
        # stamp (`DEFAULT_CLOUD_LAST_SUCCESS_ENTITY`); the settings
        # entities' `last_reported` also advances when enphase_ev re-serves
        # cached / fallback data. Entity absent on this install → fall back
        # to the settings age (multi-home). Present but unreadable → stale.
        age = self._cloud_last_success_age_s()
        if age == "absent":
            try:
                age = b._read_cloud_settings_max_age_s()  # noqa: SLF001
            except Exception:  # noqa: BLE001
                age = None
        return age is not None and age <= max_age

    def _cloud_last_success_age_s(self) -> float | str | None:
        """Review A M3: age (s) of the enphase_ev last-successful-update
        timestamp sensor. ``"absent"`` when the entity has no state object
        (not installed here); None when it exists but is unavailable /
        unparseable. Never raises."""
        from homeassistant.util import dt as dt_util
        from .energy_const import DEFAULT_CLOUD_LAST_SUCCESS_ENTITY
        b = getattr(self, "_battery", None)
        try:
            eid = (
                b._get_entity(  # noqa: SLF001
                    "cloud_last_success", DEFAULT_CLOUD_LAST_SUCCESS_ENTITY,
                )
                if b is not None else DEFAULT_CLOUD_LAST_SUCCESS_ENTITY
            )
            st = self.hass.states.get(eid) if eid else None
        except Exception:  # noqa: BLE001
            return None
        if st is None:
            return "absent"
        try:
            ts = dt_util.parse_datetime(str(st.state))
        except Exception:  # noqa: BLE001
            ts = None
        if ts is None:
            return None
        try:
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=dt_util.UTC)
            return max(0.0, (dt_util.utcnow() - ts).total_seconds())
        except Exception:  # noqa: BLE001
            return None

    def _cfg_breaker_blocks_ev_start(self) -> bool:
        """D2c: the write-leg CFG reads ON, or reads unknown/unavailable/
        missing and the D2b rule (LKG latch or ledger) says ON — the same
        rule the breaker chokepoint applies."""
        from .energy_const import DEFAULT_CHARGE_FROM_GRID_ENTITY
        b = getattr(self, "_battery", None)
        if b is None:
            return False
        try:
            eid = b._get_entity(  # noqa: SLF001
                "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                role="write",
            )
            st = self.hass.states.get(eid) if eid else None
        except Exception:  # noqa: BLE001
            return bool(
                getattr(self, "_last_known_grid_charge_on", False)
                or self._cfg_ledger_says_on()
            )
        if not eid:
            return False
        if st is not None and st.state == "on":
            return True
        # B5: only a FRESH cloud `off` is believed; a stale one falls
        # through to the D2b unknown rule below.
        if (
            st is not None and st.state == "off"
            and self._cfg_off_read_fresh(eid)
        ):
            return False
        return bool(
            getattr(self, "_last_known_grid_charge_on", False)
            or self._cfg_ledger_says_on()
        )

    def _note_cfg_unknown_forced(self, forced: bool, period: str | None) -> None:
        """R2-8 — track how long the unknown-leg path has forced breaker
        intent; page once (per boundary) after the D4 dwell when off_peak
        with an EVSE held by arbitrage."""
        from .energy_const import DEFAULT_SOC_UNTRUSTED_PAGE_DWELL_MIN
        if not forced:
            self._cfg_unknown_forced_since = None
            return
        from homeassistant.util import dt as dt_util
        now = dt_util.now()
        if self._cfg_unknown_forced_since is None:
            self._cfg_unknown_forced_since = now
        if period != "off_peak":
            return
        held = sorted(getattr(self._ev, "_paused_by_arbitrage", set()) or [])
        if not held:
            return
        dwell_s = (now - self._cfg_unknown_forced_since).total_seconds()
        if dwell_s < int(DEFAULT_SOC_UNTRUSTED_PAGE_DWELL_MIN) * 60:
            return
        page = getattr(self._battery, "page_cfg_unknown_forced", None)
        if page is not None:
            page(now, period, held)

    async def _execute_service_action(
        self, action_spec: dict[str, Any],
    ) -> ServiceDispatchResult | None:
        """Execute a single battery service call.

        B2 (EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 A2): returns a
        ``ServiceDispatchResult`` (``ok`` + exception class name + HA
        ``translation_key``) so the battery dispatch loop can record a
        failed write. ``None`` = nothing was dispatched (empty service).
        Behaviour is unchanged for every caller that ignores the result:
        the exception is still swallowed and logged here.
        """
        service = action_spec.get("service", "")
        target = action_spec.get("target", "")
        data = action_spec.get("data", {})

        if not service:
            return None

        # WIGTON-EVSE-EVIQO-1 BACKSTOP (plan §3 Table B): the guarantee behind
        # the per-owner gates — whatever owner produced it, no command to a
        # configured EVSE / plug under rate plan `none`, no battery write
        # with no battery configured. None = nothing dispatched.
        from .energy import _charger_only_backstop_drop as _backstop
        _drop = _backstop(self, service, target)
        if _drop is not None:
            _LOGGER.debug(
                "Energy: dropped %s on %s (%s)", service, target, _drop,
            )
            return None

        # EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D3: the CFG same-value re-send
        # backoff, at the pre-call site of every TICK-path service call. NOT
        # every CFG write passes here: the CoordinatorManager evaluate path
        # (`_evaluate_battery`, TOU transitions) executes its CFG action in
        # the manager. That path stamps the CFG ledger, and the verifier
        # supersedes the open CFG episode on a ledger / desire change
        # (fix-up B1 / D-HIGH-1), so it can never be paged as a rollback.
        # The gate only ever suppresses a same-value re-send (never a value
        # change); a suppressed send dispatches nothing and is marked so the
        # tap stamps the ledger and skips the outcome + verify schedule.
        # Fails open (send) on any gate error. Close notices the gate raises
        # are sent AFTER the write (fix-up B2), in the `finally` below.
        _wv_gate = getattr(self, "_write_verifier", None)
        _my_pages: Any = None
        if _wv_gate is not None:
            try:
                _suppress = await _wv_gate.cfg_resend_gate(service, target)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("CFG re-send gate raised (fail open)", exc_info=True)
                _suppress = False
            # Fix-up round 2 B-LOW-1: take the pages THIS call's gate queued,
            # so a concurrent service call cannot flush them early.
            try:
                _my_pages = _wv_gate.take_episode_pages()
            except Exception:  # noqa: BLE001
                _my_pages = None
            if _suppress is True:
                if isinstance(action_spec, dict):
                    action_spec["_resend_suppressed"] = True
                _LOGGER.debug(
                    "Energy: CFG re-send suppressed %s on %s (backoff)",
                    service, target,
                )
                return None

        try:
            if "." not in service:
                _LOGGER.warning("Energy: malformed service string: %s", service)
                return ServiceDispatchResult(False, "malformed_service", None)
            domain, svc = service.split(".", 1)
            svc_data = {**data}
            if target and "entity_id" not in svc_data:
                svc_data["entity_id"] = target

            await self.hass.services.async_call(domain, svc, svc_data, blocking=True)
            _LOGGER.info("Energy: executed %s on %s", service, target)
            # ENERGY-POOL-ACTUATION-NOT-IN-ACTIVITY-LOG-1: log charger
            # actuations to ura_activity_log so onset-hold/release rows
            # can be correlated with the applied turn_on/off. Diagnostic
            # ONLY — wrapped so it can never poison the control path.
            self._log_charger_actuation(service, target, action_spec)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.exception("Energy: failed to execute %s on %s", service, target)
            return ServiceDispatchResult(
                False,
                type(exc).__name__,
                getattr(exc, "translation_key", None),
            )
        finally:
            # Fix-up B2 / D-LOW-1: close notices the gate queued go out only
            # now, after the write was dispatched (tracked tasks).
            _flush = getattr(_wv_gate, "flush_episode_pages", None)
            if _flush is not None and _my_pages:
                try:
                    _flush(_my_pages)
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("episode page flush raised", exc_info=True)
        return ServiceDispatchResult(True, None, None)

    def _log_charger_actuation(
        self, service: str, target: str, action_spec: dict[str, Any]
    ) -> None:
        """Diagnostic: activity-log a charger switch.turn_on/off.

        Filtered to switch domain and charger-target entities (EV switch
        field or plug entity_id). Best-effort — never raises."""
        try:
            if service not in ("switch.turn_on", "switch.turn_off"):
                return
            if not target:
                return
            kind = None
            charger_id = None
            power = None
            try:
                ev = self._ev
                for eid, cfg in getattr(ev, "_evse", {}).items():
                    if cfg.get("switch") == target:
                        kind = "ev"
                        charger_id = eid
                        pw_ent = cfg.get("power")
                        if pw_ent:
                            # WIGTON-EVSE-EVIQO-1: kW-aware (shared helper).
                            from .energy_pool import power_state_watts as _psw
                            power = _psw(self.hass.states.get(pw_ent))
                        break
            except Exception:
                pass
            if kind is None:
                try:
                    plugs = getattr(self._smart_plugs, "_plugs", []) or []
                    if target in plugs:
                        kind = "plug"
                        charger_id = target
                        # EV-L1-CHARGING-STATUS-1: the outlet has no meter;
                        # its draw is the circuit above its base load.
                        power = self._smart_plugs.l1_net_watts()
                except Exception:
                    pass
            if kind is None:
                return  # not a charger — skip
            # H1 fix: edge-cache keyed by (target, action). Off-peak
            # ensure-on re-issues switch.turn_on idempotently every
            # decision tick (Bug Class #43); without a per-actuation
            # dedupe here the applier would emit ~190 rows/night for
            # 2 chargers, re-tripping the v4.7.33 write-flood class.
            # Cache the last-emitted action per target; log ONLY on
            # transition. `power` fluctuates each tick and is
            # DELIBERATELY excluded from the cache key so it never
            # defeats the dedupe (it lives in the description only).
            cache = getattr(self, "_charger_actuation_log_state", None)
            if cache is None:
                cache = {}
                self._charger_actuation_log_state = cache
            prev = cache.get(target)
            if prev == service:
                return  # unchanged — suppress
            cache[target] = service
            # Collect pause-owner memberships (best-effort).
            owners = []
            try:
                ctrl = self._ev if kind == "ev" else self._smart_plugs
                for attr in (
                    "_paused_by_us", "_paused_by_battery_drain",
                    "_paused_by_grid_cap", "_paused_by_fill_priority",
                    "_paused_by_arbitrage", "_paused_by_dp",
                    "_paused_by_blind_window", "_paused_by_load_shed",
                ):
                    coll = getattr(ctrl, attr, None)
                    if coll and (charger_id in coll):
                        owners.append(attr.replace("_paused_by_", ""))
            except Exception:
                pass
            action = "charger_on" if service == "switch.turn_on" else "charger_off"
            pw_str = f"{power:.0f}W" if isinstance(power, (int, float)) else "unknown"
            owners_str = ",".join(owners) if owners else "none"
            # EC-EV-TOGGLE-TRIPWIRE-1 — count strategy-caused EVSE
            # toggles only. Operator/manual switch flips never reach
            # this tap (they do not go through `_execute_service_action`
            # — HA mutates the switch state directly). Force-charge is a
            # legitimate strategy override and is EXCLUDED to avoid
            # falsely alarming when the operator schedules a charge.
            # Counted AFTER the per-target dedupe above so idempotent
            # re-issues of the same action do not inflate the count.
            try:
                if kind == "ev":
                    fc_active = False
                    try:
                        fc_active = bool(
                            self._ev._is_force_charge_active()  # noqa: SLF001
                        )
                    except Exception:  # noqa: BLE001
                        fc_active = False
                    if (
                        not fc_active
                        and getattr(self, "_write_verifier", None) is not None
                    ):
                        self.hass.async_create_task(
                            self._write_verifier.note_ev_toggle(
                                charger_id=str(charger_id),
                                action=action,
                                pause_owners=list(owners),
                            )
                        )
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "ev_toggle_tripwire dispatch failed", exc_info=True,
                )
            desc = (
                f"kind={kind} charger={charger_id} power={pw_str} "
                f"pause_owners={owners_str}"
            )
            try:
                activity_logger = self.hass.data.get(_DOMAIN, {}).get("activity_logger")
                if not activity_logger:
                    return
                self.hass.async_create_task(
                    activity_logger.log(
                        coordinator="energy_pool",
                        action=action,
                        description=desc,
                        room=None,
                        entity_id=target,
                    )
                )
            except Exception:
                _LOGGER.debug("charger actuation log dispatch failed", exc_info=True)
        except Exception:  # noqa: BLE001 — telemetry must never break control
            _LOGGER.debug("_log_charger_actuation failed", exc_info=True)

    def _get_active_weather_entity(self) -> str | None:
        """Return the active weather entity ID.

        v4.7.x Cycle A: Prefers WeatherProviderManager.active_provider;
        falls back to self._weather_entity (legacy CONF_ENERGY_WEATHER_ENTITY).
        """
        try:
            from ..const import DOMAIN as _DOMAIN_KEY
            weather_mgr = self.hass.data.get(_DOMAIN_KEY, {}).get("weather_manager")
            if weather_mgr is not None:
                active = weather_mgr.active_provider
                if active:
                    return active
        except Exception:
            pass
        return self._weather_entity or None

    async def _update_forecast_temps(self) -> None:
        """Fetch daily forecast high/low via weather.get_forecasts service.

        v4.7.x Cycle A: Routes through WeatherProviderManager when available,
        falling back to the legacy single-provider path for back-compat.
        Caches results in _cached_forecast_high/_cached_forecast_low +
        _cached_apparent_forecast_high.
        Modern HA (2024.3+) removed forecast from weather entity attributes.
        """
        # v4.7.x: Try WeatherProviderManager first (A4 migration)
        try:
            from ..const import DOMAIN as _DOMAIN_KEY
            weather_mgr = self.hass.data.get(_DOMAIN_KEY, {}).get("weather_manager")
        except Exception:
            weather_mgr = None

        if weather_mgr is not None:
            try:
                forecast = await weather_mgr.get_today_forecast()
                if forecast is not None:
                    if forecast.raw_high is not None:
                        self._cached_forecast_high = forecast.raw_high
                    if forecast.raw_low is not None:
                        self._cached_forecast_low = forecast.raw_low
                    # Cache apparent high separately for EnergyConstraint payload
                    self._cached_apparent_forecast_high = forecast.apparent_high
                    _LOGGER.debug(
                        "Forecast temps via WeatherProviderManager: "
                        "raw_high=%s raw_low=%s apparent_high=%s provider=%s",
                        self._cached_forecast_high,
                        self._cached_forecast_low,
                        self._cached_apparent_forecast_high,
                        forecast.provider_id,
                    )
                    return
            except Exception as exc:
                _LOGGER.warning(
                    "WeatherProviderManager.get_today_forecast failed, "
                    "falling back to legacy path: %s", exc
                )

        # Legacy path: direct hass.services.async_call using predictor's weather entity
        weather_eid = None
        if self._predictor:
            weather_eid = getattr(self._predictor, "_weather_entity", None)
        if not weather_eid:
            return

        try:
            response = await self.hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": weather_eid, "type": "daily"},
                blocking=True,
                return_response=True,
            )
            if not response:
                _LOGGER.warning("Forecast service returned empty response for %s", weather_eid)
                return
            if weather_eid not in response:
                _LOGGER.warning(
                    "Forecast response missing key %s, got keys: %s",
                    weather_eid, list(response.keys()),
                )
                return
            forecasts = response[weather_eid].get("forecast", [])
            if forecasts and isinstance(forecasts, list) and len(forecasts) > 0:
                today = forecasts[0]
                th = today.get("temperature")
                if th is not None:
                    try:
                        self._cached_forecast_high = float(th)
                    except (ValueError, TypeError):
                        pass
                tl = today.get("templow")
                if tl is not None:
                    try:
                        self._cached_forecast_low = float(tl)
                    except (ValueError, TypeError):
                        pass
                _LOGGER.debug(
                    "Forecast temps: high=%s low=%s from %s",
                    self._cached_forecast_high, self._cached_forecast_low, weather_eid,
                )
        except Exception as exc:
            _LOGGER.warning("Failed to fetch weather forecast for %s: %s", weather_eid, exc)

    # =================================================================
    # EC-COST-AND-FORECAST-MATH-1 Build 2: D8 / D3 / D4 / D5 / D9 runtime
    # =================================================================

    def _maybe_schedule_forecast_refresh(self, now=None) -> None:
        """Schedule (never await) the Build-2 forecast refresh
        (``_forecast_tick``) as a single-flight tracked background task;
        cancelled at teardown by ``_cancel_utility_refresh``. Each hook
        rate-limits itself (list TTL / FORECAST_TOMORROW_REFRESH_S)."""
        if not getattr(self, "_enabled", True):
            return
        if getattr(self, "_ec_stopping", False) is True:
            return
        if getattr(self, "_forecast_tick_inflight", False):
            return
        if now is None:
            from homeassistant.util import dt as _dtu
            now = _dtu.now()
        self._forecast_tick_inflight = True
        coro = self._forecast_tick_bg(now)
        try:
            _bg = getattr(self.hass, "async_create_background_task", None)
            task = (_bg(coro, "ura_ec_forecast_refresh") if _bg
                    else self.hass.async_create_task(coro))
        except Exception:  # noqa: BLE001
            coro.close()
            self._forecast_tick_inflight = False
            raise
        self._forecast_tick_task = task

    async def _forecast_tick_bg(self, now) -> None:
        try:
            await self._forecast_tick(now)
        finally:
            self._forecast_tick_inflight = False

    def _apply_cached_shadow_temp(self, now) -> None:
        """D8 inline (decision tick): today's shadow temp from the cached
        list only; never fetches. No cache / aged out -> None."""
        from homeassistant.util import dt as _dtu
        from .energy_forecast_tomorrow import temp_feature
        hl = self._cached_forecast_temps_for_date(_dtu.as_local(now).date())
        self._predictor.set_shadow_temp(temp_feature(hl))

    def _cached_forecast_temps_for_date(self, target):
        import time as _time
        from .energy_const import FORECAST_DATE_CACHE_MAX_AGE_S
        from .energy_forecast_tomorrow import select_forecast_for_date
        cache = getattr(self, "_forecast_list_cache", None)
        eid = self._get_active_weather_entity()
        if (not eid or cache is None or cache[0] != eid
                or _time.monotonic() - cache[1] >= FORECAST_DATE_CACHE_MAX_AGE_S):
            return None
        return select_forecast_for_date(cache[2], target)

    async def _forecast_tick(self, now) -> None:
        """Build-2 hooks (background task, review B1), each isolated: a
        failure never touches the decision tick (display-only values)."""
        try:
            await self._set_predictor_shadow_temp(now)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("D8 shadow temp refresh failed", exc_info=True)
        try:
            await self._async_refresh_tomorrow_forecast(now)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("tomorrow forecast refresh failed", exc_info=True)
        try:
            await self._refresh_buffer_need_forecast(now)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            # Fail closed: the battery keeps its last forecast (aged out
            # after BUFFER_NEED_FORECAST_MAX_AGE_S → cap).
            _LOGGER.warning("buffer-need window forecast refresh failed",
                            exc_info=True)
        try:
            await self._refresh_peak_export_forecast(now)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — fail closed: stop level None → OFF
            _LOGGER.warning("peak export forecast refresh failed", exc_info=True)

    async def _prime_buffer_need_forecast(self, now) -> None:
        """EC strategy revision b1 (review B-M1 / D-LOW-1): compute the R2
        window forecast once in setup, BEFORE the decision timer starts, so
        the first tick after a restart/reload sees the need-sized target
        (not the cap). Bounded; never raises (fail closed = cap)."""
        from .energy_const import BUFFER_NEED_PRIME_TIMEOUT_S
        try:
            await asyncio.wait_for(
                self._refresh_buffer_need_forecast(now),
                timeout=BUFFER_NEED_PRIME_TIMEOUT_S,
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — incl. timeout: seam fails closed
            _LOGGER.warning(
                "Buffer need (R2) forecast prime at setup failed; first "
                "ticks use the cap until the forecast task runs",
                exc_info=True,
            )

    async def _refresh_buffer_need_forecast(self, now) -> None:
        """EC strategy revision b1 R2 producer (REV 2 F6).

        For the battery's next attain target window, when R2 sizes it
        (`BatteryStrategy.buffer_need_window`), compute the mean true net
        load of the same LOCAL clock window over the previous
        FORECAST_PERIOD_MIX_DAYS days from URA's energy_history and push it
        to the battery. Fewer than FORECAST_PERIOD_MIX_MIN_DAYS usable days
        → pushes kwh=None (the seam fails closed to the cap). Rate-limited
        to BUFFER_NEED_FORECAST_REFRESH_S per window key. Runs in the
        forecast background task, never on the decision tick.
        """
        from datetime import timedelta as _td
        from homeassistant.util import dt as _dtu
        from .energy_const import (
            BATTERY_CAPACITY_KWH,
            BUFFER_NEED_FORECAST_REFRESH_S,
            FORECAST_PERIOD_MIX_DAYS,
            FORECAST_PERIOD_MIX_MIN_DAYS,
        )
        from .energy_forecast_tomorrow import (
            local_day_bounds_utc_naive, window_net_load_forecast,
        )
        win = self._battery.buffer_need_window(now, "off_peak")
        if win is None:
            return
        start, end, season = win
        key = (season, start.hour, end.hour)
        last = getattr(self, "_buffer_need_forecast_last", None)
        if (
            last is not None and last[0] == key
            and (now - last[1]).total_seconds() < BUFFER_NEED_FORECAST_REFRESH_S
        ):
            return
        database = self.hass.data.get(_DOMAIN, {}).get("database")
        if database is None:
            return
        today = _dtu.as_local(now).date()
        since, _ = local_day_bounds_utc_naive(
            today - _td(days=FORECAST_PERIOD_MIX_DAYS))
        rows = await database.get_energy_history_window_rows(since)
        capacity = self._battery._battery_capacity_kwh() or float(BATTERY_CAPACITY_KWH)
        kwh, days = window_net_load_forecast(
            rows, start_hour=start.hour, end_hour=end.hour, today=today,
            days=FORECAST_PERIOD_MIX_DAYS, min_days=FORECAST_PERIOD_MIX_MIN_DAYS,
            capacity_kwh=capacity, rte=self._battery.round_trip_efficiency,
        )
        self._battery.set_window_net_load_forecast(key, kwh, days, now)
        self._buffer_need_forecast_last = (key, now)
        _LOGGER.info(
            "Buffer need (R2) window %s %02d-%02d: forecast net load %s kWh "
            "over %d day(s)",
            season, start.hour, end.hour,
            f"{kwh:.1f}" if kwh is not None else "None", days,
        )

    async def _fetch_daily_forecast_list(self, entity_id: str) -> list | None:
        """Full ``weather.get_forecasts`` daily list (bounded). The WPM
        keeps only ``forecasts[0]``, so D8 fetches the list itself."""
        from .energy_const import FORECAST_FETCH_TIMEOUT_S
        try:
            async with asyncio.timeout(FORECAST_FETCH_TIMEOUT_S):
                response = await self.hass.services.async_call(
                    "weather", "get_forecasts",
                    {"entity_id": entity_id, "type": "daily"},
                    blocking=True, return_response=True,
                )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            _LOGGER.debug("D8 forecast list fetch failed for %s", entity_id,
                          exc_info=True)
            return None
        forecasts = ((response or {}).get(entity_id) or {}).get("forecast")
        return forecasts if isinstance(forecasts, list) else None

    async def async_forecast_temps_for_date(self, target) -> tuple[float, float] | None:
        """D8: (high, low) of the active provider's daily entry whose
        datetime is LOCAL ``target``; None when absent (no fallback: never
        index-based, never forecast[0], never the current temperature).

        The full list is cached per provider for FORECAST_DATE_CACHE_TTL_S
        and every target date resolves from that one fetch.
        """
        import time as _time
        from .energy_const import (
            FORECAST_DATE_CACHE_MAX_AGE_S, FORECAST_DATE_CACHE_TTL_S,
        )
        from .energy_forecast_tomorrow import select_forecast_for_date
        eid = self._get_active_weather_entity()
        if not eid:
            return None
        cache = getattr(self, "_forecast_list_cache", None)
        now_m = _time.monotonic()
        if (cache is None or cache[0] != eid
                or now_m - cache[1] >= FORECAST_DATE_CACHE_TTL_S):
            forecasts = await self._fetch_daily_forecast_list(eid)
            if forecasts is not None:
                self._forecast_list_cache = (eid, now_m, forecasts)
            elif cache is None or cache[0] != eid:
                self._forecast_list_cache = (eid, now_m, [])
            # else (review B4): failed fetch keeps the old list WITH ITS
            # ORIGINAL timestamp, so it ages out below; never re-stamped.
            cache = self._forecast_list_cache
        if now_m - cache[1] >= FORECAST_DATE_CACHE_MAX_AGE_S:
            return None  # aged out: no stale fallback
        return select_forecast_for_date(cache[2], target)

    async def _set_predictor_shadow_temp(self, now) -> None:
        """D8: feed today's forecast (high+low)/2 to the predictor's SHADOW
        arm only (INV-SHADOW-1: ``temp``/legacy/consumed untouched)."""
        from homeassistant.util import dt as _dtu
        from .energy_forecast_tomorrow import temp_feature
        hl = await self.async_forecast_temps_for_date(_dtu.as_local(now).date())
        self._predictor.set_shadow_temp(temp_feature(hl))

    # --- recorder daily inputs (hvac_zone) -------------------------------
    def _forecast_input_statistic_ids(self) -> tuple[set[str], set[str]]:
        from .energy_const import HVAC_ZONE_REGRESSION_V1
        energy = {z["energy"] for z in HVAC_ZONE_REGRESSION_V1["zones"]}
        temps = {z["indoor"] for z in HVAC_ZONE_REGRESSION_V1["zones"]}
        return energy, temps

    async def _query_forecast_input_statistics(self, start_utc):
        """Hourly change/max/min rows on the RECORDER executor (the
        _query_utility_statistics pattern; recorder is lazy-imported)."""
        from homeassistant.components.recorder import (  # noqa: PLC0415
            get_instance as _recorder_get_instance,
        )
        from homeassistant.components.recorder.statistics import (  # noqa: PLC0415
            statistics_during_period,
        )
        energy, temps = self._forecast_input_statistic_ids()
        return await _recorder_get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass, start_utc, None, energy | temps, "hour",
            {"energy": "kWh", "temperature": "°F"},
            {"change", "max", "min"},
        )

    def _bucket_forecast_inputs(self, result) -> dict[str, dict]:
        """{statistic_id: {local_date: kWh | (high+low)/2}}; days with fewer
        than FORECAST_MIN_HOURS_PER_DAY hourly rows are dropped."""
        from datetime import datetime as _dt, timezone as _tz
        from homeassistant.util import dt as _dtu
        from .energy_const import FORECAST_MIN_HOURS_PER_DAY
        energy, temps = self._forecast_input_statistic_ids()
        out: dict[str, dict] = {}
        for sid, rows in (result or {}).items():
            agg: dict = {}
            for row in rows or []:
                st = row.get("start")
                if isinstance(st, (int, float)):
                    st = _dt.fromtimestamp(st, _tz.utc)
                if st is None:
                    continue
                d = _dtu.as_local(st).date()
                a = agg.setdefault(d, [0.0, None, None, 0])
                if sid in energy:
                    ch = row.get("change")
                    if ch is None or ch < 0:
                        continue
                    a[0] += float(ch)
                else:
                    mx, mn = row.get("max"), row.get("min")
                    if mx is None or mn is None:
                        continue
                    a[1] = mx if a[1] is None else max(a[1], mx)
                    a[2] = mn if a[2] is None else min(a[2], mn)
                a[3] += 1
            out[sid] = {
                d: (a[0] if sid in energy else (a[1] + a[2]) / 2.0)
                for d, a in agg.items()
                if a[3] >= FORECAST_MIN_HOURS_PER_DAY
                and (sid in energy or a[1] is not None)
            }
        return out

    def _schedule_forecast_inputs_refresh(self, now) -> None:
        """Tracked background refresh of the recorder daily inputs, at most
        every FORECAST_DAILY_INPUTS_REFRESH_S; cancelled at teardown."""
        from datetime import timedelta as _td
        from .energy_const import FORECAST_DAILY_INPUTS_REFRESH_S
        if getattr(self, "_ec_stopping", False) is True:
            return  # review B3: never schedule on a torn-down EC
        if getattr(self, "_forecast_inputs_inflight", False):
            return
        components = getattr(getattr(self.hass, "config", None), "components", ())
        if "recorder" not in components:
            return
        last = getattr(self, "_forecast_inputs_last_run", None)
        if last is not None and (now - last) < _td(seconds=FORECAST_DAILY_INPUTS_REFRESH_S):
            return
        self._forecast_inputs_inflight = True
        self._forecast_inputs_last_run = now
        coro = self._async_refresh_forecast_inputs(now)
        try:
            _bg = getattr(self.hass, "async_create_background_task", None)
            task = (_bg(coro, "ura_ec_forecast_inputs_refresh") if _bg
                    else self.hass.async_create_task(coro))
        except Exception:  # noqa: BLE001
            coro.close()
            self._forecast_inputs_inflight = False
            raise
        self._forecast_inputs_task = task

    async def _async_refresh_forecast_inputs(self, now) -> None:
        from datetime import timedelta as _td
        from homeassistant.util import dt as _dtu
        try:
            start = _dtu.as_utc(_dtu.start_of_local_day(
                _dtu.as_local(now) - _td(days=16)))
            result = await self._query_forecast_input_statistics(start)
            self._forecast_daily_inputs = self._bucket_forecast_inputs(result)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            _LOGGER.debug("forecast daily inputs refresh failed", exc_info=True)
        finally:
            self._forecast_inputs_inflight = False

    # --- D4 period mix ---------------------------------------------------
    async def _refresh_period_mix(self, now) -> None:
        from datetime import timedelta as _td
        from homeassistant.util import dt as _dtu
        from .energy_const import FORECAST_PERIOD_MIX_DAYS
        from .energy_forecast_tomorrow import (
            bucket_period_mix, local_day_bounds_utc_naive,
        )
        database = self.hass.data.get(_DOMAIN, {}).get("database")
        if database is None:
            return
        today = _dtu.as_local(now).date()
        since, _ = local_day_bounds_utc_naive(
            today - _td(days=FORECAST_PERIOD_MIX_DAYS))
        _, until = local_day_bounds_utc_naive(today - _td(days=1))
        rows = await database.get_energy_history_kwh_rows(since)
        rows = [r for r in rows if r[0] < until]  # whole local days only
        self._period_mix, self._period_mix_days = bucket_period_mix(rows, self._tou)

    def price_net_kwh(self, net_kwh: float, day) -> tuple[float, dict]:
        """D4 public pricer: per-period kWh shares x live TOU rates for
        local ``day`` (INV-FC-2 / INV-RATE-1)."""
        from .energy_const import FORECAST_PERIOD_MIX_MIN_DAYS
        from .energy_forecast_tomorrow import price_net_kwh
        return price_net_kwh(
            net_kwh, getattr(self, "_period_mix", None), self._tou, day,
            FORECAST_PERIOD_MIX_MIN_DAYS, getattr(self, "_period_mix_days", 0),
        )

    # --- D3 / D9 arms ------------------------------------------------------
    def _consumption_arms(self, target, temp, daily_rows) -> dict[str, dict]:
        """Every consumption arm for LOCAL ``target`` (no adjustment factor
        except dow_legacy, which mirrors what the EC consumes)."""
        from datetime import datetime as _dt, time as _time
        from homeassistant.util import dt as _dtu
        from .energy_const import (
            CONSUMPTION_REGRESSION_V1, CONSUMPTION_REGRESSION_V2,
            HVAC_ZONE_REGRESSION_V1,
        )
        from .energy_forecast import compute_consumption_regression
        from .energy_forecast_tomorrow import hvac_zone_consumption, trailing_mean

        inputs = getattr(self, "_forecast_daily_inputs", None) or {}
        arms: dict[str, dict] = {}
        v1 = compute_consumption_regression(target, temp, CONSUMPTION_REGRESSION_V1)[0]
        arms["v1"] = {"kwh": v1, "missing": None if v1 is not None else "forecast_temp"}
        v2 = compute_consumption_regression(target, temp, CONSUMPTION_REGRESSION_V2)[0]
        missing = None if v2 is not None else "forecast_temp"
        arms["v2"] = {"kwh": v2, "missing": missing}

        zones = HVAC_ZONE_REGRESSION_V1["zones"]
        indoor = [trailing_mean(inputs.get(z["indoor"]) or {}, target,
                                HVAC_ZONE_REGRESSION_V1["indoor_trailing_days"])
                  for z in zones]
        cons_by_date = {}
        for r in daily_rows:
            try:
                d = _dt.strptime(r["date"], "%Y-%m-%d").date()
            except (TypeError, ValueError, KeyError):
                continue
            c = r.get("consumption_kwh")
            ac = [(inputs.get(z["energy"]) or {}).get(d) for z in zones]
            if c is not None and all(a is not None for a in ac):
                cons_by_date[d] = float(c) - sum(ac)
        base = trailing_mean(cons_by_date, target,
                             HVAC_ZONE_REGRESSION_V1["base_trailing_days"])
        hz = hvac_zone_consumption(HVAC_ZONE_REGRESSION_V1, temp, indoor, base)
        arms["hvac_zone"] = {"kwh": hz, "missing": None if hz is not None else (
            "forecast_temp" if temp is None else "hvac_zone_history")}

        noon = _dt.combine(target, _time(12), tzinfo=_dtu.get_default_time_zone())
        legacy, _src = self._predictor._compute_legacy(noon, temp)
        arms["dow_legacy"] = {
            "kwh": max(0.1, legacy * self._predictor._adjustment_factor),
            "missing": None,
        }
        from datetime import timedelta as _td
        week_ago = (target - _td(days=7)).isoformat()
        wp = next((r.get("consumption_kwh") for r in daily_rows
                   if r.get("date") == week_ago), None)
        arms["weekly_persistence"] = {
            "kwh": float(wp) if wp is not None else None,
            "missing": None if wp is not None else "history",
        }
        return arms

    async def _async_refresh_tomorrow_forecast(self, now) -> None:
        """D3 Option A + D5 log. Rate-limited to FORECAST_TOMORROW_REFRESH_S;
        display-only (no decision consumer)."""
        from datetime import timedelta as _td
        from homeassistant.util import dt as _dtu
        from .energy_const import (
            CONSUMPTION_REGRESSION_ACTIVE, FORECAST_LOG_LOCAL_HOUR,
            FORECAST_NET_BIAS_DAYS, FORECAST_TOMORROW_REFRESH_S,
        )
        from .energy_forecast_tomorrow import net_bias, predict_net, temp_feature

        last = getattr(self, "_tomorrow_forecast_last", None)
        if last is not None and (now - last) < _td(seconds=FORECAST_TOMORROW_REFRESH_S):
            return
        self._tomorrow_forecast_last = now
        self._schedule_forecast_inputs_refresh(now)
        database = self.hass.data.get(_DOMAIN, {}).get("database")
        local_now = _dtu.as_local(now)
        target = local_now.date() + _td(days=1)  # INV-FC-1: LOCAL tomorrow

        hl = await self.async_forecast_temps_for_date(target)
        temp = temp_feature(hl)
        solar = self._battery.solcast_tomorrow
        rows = (await database.get_energy_daily_balance_recent(30)
                if database is not None else [])
        bias = net_bias(rows, FORECAST_NET_BIAS_DAYS)
        await self._refresh_period_mix(now)
        arms = self._consumption_arms(target, temp, rows)

        for name, a in arms.items():
            net = predict_net(a["kwh"], solar, bias)
            a["net_kwh"] = net
            a["cost"] = (self.price_net_kwh(net, target)[0]
                         if net is not None else None)
        sel = arms[CONSUMPTION_REGRESSION_ACTIVE]
        missing = ("forecast_temp" if temp is None else
                   "solcast" if solar is None else sel["missing"])
        cost_meta = (self.price_net_kwh(sel["net_kwh"], target)[1]
                     if sel["net_kwh"] is not None else {})
        self._tomorrow_forecast = {
            "target_date": target.isoformat(),
            "consumption_kwh": _r(sel["kwh"]),
            "solar_kwh": _r(solar),
            "bias_kwh": round(bias, 1),
            "raw_net_kwh": _r(sel["net_kwh"]),
            "cost": None if sel["cost"] is None else round(sel["cost"], 2),
            "temp_used": _r(temp),
            "forecast_high": hl[0] if hl else None,
            "forecast_low": hl[1] if hl else None,
            "model_arm": CONSUMPTION_REGRESSION_ACTIVE,
            "method": "v1_solcast",
            "missing_input": missing if sel["net_kwh"] is None else None,
            "arms": {k: {"consumption_kwh": _r(v["kwh"]),
                         "net_kwh": _r(v["net_kwh"]),
                         "missing_input": v["missing"]}
                     for k, v in arms.items()},
            **cost_meta,
        }

        # Review B2: an incomplete prediction (active arm's net None, e.g.
        # weather not yet serving after a restart) is NOT logged and not
        # marked logged, so a later refresh retries; the DB keeps the first
        # complete rows (INSERT OR IGNORE).
        if (database is not None and local_now.hour >= FORECAST_LOG_LOCAL_HOUR
                and sel["net_kwh"] is not None
                and getattr(self, "_forecast_logged_for", None) != target):
            made_at = _dtu.as_utc(now).isoformat()
            batch = [
                (target.isoformat(), name, made_at, a["kwh"], solar,
                 a["net_kwh"], a["cost"], temp,
                 1 if name == self._consumed_arm_name() else 0)
                for name, a in arms.items()
            ]
            if await database.log_forecast_batch(batch):
                self._forecast_logged_for = target
        await self._refresh_forecast_accuracy(now)

    def _consumed_arm_name(self) -> str:
        """The arm the EC actually consumes (D5 ``consumed=1``)."""
        from .energy_const import CONF_R1_ESTIMATOR_SHADOW_ONLY
        return "dow_legacy" if CONF_R1_ESTIMATOR_SHADOW_ONLY else "v1"

    async def _refresh_forecast_accuracy(self, now) -> None:
        """D5 per-arm accuracy from energy_forecast_log JOIN energy_daily."""
        from datetime import timedelta as _td
        from homeassistant.util import dt as _dtu
        from .energy_const import CONSUMPTION_REGRESSION_ACTIVE
        from .energy_forecast_tomorrow import forecast_accuracy
        database = self.hass.data.get(_DOMAIN, {}).get("database")
        if database is None:
            return
        today = _dtu.as_local(now).date()
        rows = await database.get_forecast_log_joined(
            (today - _td(days=30)).isoformat())
        self._forecast_accuracy_by_arm = forecast_accuracy(
            rows, today, CONSUMPTION_REGRESSION_ACTIVE)

    @property
    def tomorrow_forecast(self) -> dict[str, Any]:
        """D3 snapshot (+ D5 accuracy attrs)."""
        out = dict(getattr(self, "_tomorrow_forecast", None) or {})
        acc = getattr(self, "_forecast_accuracy_by_arm", None)
        if acc:
            out["accuracy"] = acc
        return out

    async def _async_evaluate_dynamic_presets(self) -> None:
        """Evaluate dynamic-preset overrides for all opted-in canonical HVAC zones.

        v4.7.1 Cycle B: Called once per EC decision tick (5-min cadence).
        Evaluation always runs (even in observation mode — Bug #23: gate is on actuation side).
        Results stored in self._dynamic_preset_overrides for sensor visibility.

        Does nothing when:
        - Master kill switch is OFF (CONF_DYNAMIC_PRESET_ENABLED=False)
        - WeatherProviderManager has no cached forecast
        """
        try:
            from ..const import DOMAIN as _DOMAIN_KEY, CONF_ENTRY_TYPE, ENTRY_TYPE_COORDINATOR_MANAGER
            from .energy_const import CONF_DYNAMIC_PRESET_DWELL_MINUTES, CONF_DYNAMIC_PRESET_HYSTERESIS_F

            # Read master enable from EC attribute (mirrors how other EC sub-switches work)
            if not self._dynamic_preset_enabled:
                _LOGGER.debug("DynamicPreset: master switch OFF — skipping evaluation")
                return

            # Read current CM options for DynamicPresetOverrideSource config (Bug #14)
            cm_options: dict = {}
            for entry in self.hass.config_entries.async_entries(_DOMAIN_KEY):
                if {**entry.data, **entry.options}.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_COORDINATOR_MANAGER:
                    cm_options = {**entry.data, **entry.options}
                    break

            # Get WPM forecast availability (Bug #5 — defer if no forecast)
            weather_mgr = self.hass.data.get(_DOMAIN_KEY, {}).get("weather_manager")
            if weather_mgr is None:
                _LOGGER.debug("DynamicPreset: no WeatherProviderManager — skipping")
                return
            apparent_high = weather_mgr.current_apparent_forecast_high()
            if apparent_high is None:
                _LOGGER.debug("DynamicPreset: no cached forecast — skipping")
                return

            # Get house_state for offset-reset check
            house_state = self._get_house_state()

            # Lazily instantiate DynamicPresetOverrideSource (avoids circular import).
            # Bug Class #45: use bound method _get_cm_options instead of
            # lambda: cm_options. The lambda would capture the local from the
            # FIRST call; subsequent calls would see stale config.
            if self._dynamic_preset_source is None:
                from .dynamic_preset import DynamicPresetOverrideSource
                self._dynamic_preset_source = DynamicPresetOverrideSource(
                    hass=self.hass,
                    get_options=self._get_cm_options,
                )

            # Enumerate opted-in canonical HVAC zones
            from .hvac_zones import iter_canonical_hvac_zones
            from ..const import ENTRY_TYPE_ZONE_MANAGER
            canonical_zones = iter_canonical_hvac_zones(self.hass)

            # Build zone_data lookup from Zone Manager entry
            zm_zones: dict = {}
            for entry in self.hass.config_entries.async_entries(_DOMAIN_KEY):
                merged = {**entry.data, **entry.options}
                if merged.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE_MANAGER:
                    zm_zones = merged.get("zones", {})
                    break

            updated_overrides: dict[str, list] = {}
            # v4.7.7 B2: per-zone skip reasons captured for sensor exposure.
            # Built per-tick; replaces the previous tick's snapshot.
            updated_skip_reasons: dict[str, str] = {}
            for zone_info in canonical_zones:
                zone_id = zone_info["zone_id"]
                zone_name = zone_info["zone_name"]

                # Get zone_data from Zone Manager.
                # v4.7.5 D3 Lazy Canonical Resolution (post-review M3+A-H3):
                # tightened 3-step resolution:
                #   1) Direct match on the raw zone_name (covers solo zones
                #      AND post-v4.7.5 mirrored siblings where any constituent
                #      key returns equivalent data).
                #   2) Merged canonical label — split on " + " and resolve to
                #      the first constituent that's present in zm_zones.
                #      Zone names containing " + " are rejected at
                #      config-flow validate time (see config_flow.py
                #      _ZONE_NAME_PLUS_SEPARATOR_RE), so a positive " + "
                #      check here cannot collide with a real zone name.
                #   3) Fallback on zone_id (legacy / migration paths only) —
                #      kept last so a zone literally named "zone_N" can't
                #      shadow a real canonical resolution.
                # See QUALITY_CONTEXT.md "Lazy Canonical Resolution".
                zone_data = zm_zones.get(zone_name)
                # v4.7.7 B2: track whether canonical resolution failed for
                # this zone so we can surface it as skip_reason later.
                _canonical_resolution_failed = False
                if not zone_data and " + " in zone_name:
                    parts = [p.strip() for p in zone_name.split(" + ")]
                    parts = [p for p in parts if p]
                    matched_parts = [p for p in parts if p in zm_zones]
                    if matched_parts:
                        zone_data = zm_zones[matched_parts[0]]
                    else:
                        _canonical_resolution_failed = True
                        _LOGGER.warning(
                            "DynamicPreset zone=%s: canonical-merged label "
                            "did not resolve to any known house zone "
                            "(parts=%s, zm_zones keys=%s); skipping DPM eval",
                            zone_name, parts, list(zm_zones.keys()),
                        )
                if not zone_data:
                    zone_data = zm_zones.get(zone_id, {})

                # Get delta for this zone from WPM
                try:
                    delta = weather_mgr.baseline_delta_for_zone(zone_id, "home")
                    baseline_high = None
                    if delta is not None and apparent_high is not None:
                        baseline_high = apparent_high - delta
                except Exception:
                    _LOGGER.debug("DynamicPreset zone=%s: delta computation failed", zone_id, exc_info=True)
                    delta = None
                    baseline_high = None

                try:
                    # v4.7.7 B2: use the reason-aware variant so we can
                    # surface why each zone was skipped in the
                    # `skipped_zones_with_reason` sensor attribute.
                    overrides, skip_reason = await (
                        self._dynamic_preset_source.async_evaluate_with_reason(
                            zone_id=zone_id,
                            zone_data=zone_data,
                            delta=delta,
                            house_state=house_state,
                            apparent_high=apparent_high,
                            baseline_high=baseline_high,
                        )
                    )
                    updated_overrides[zone_id] = overrides
                    if overrides:
                        _LOGGER.debug(
                            "DynamicPreset zone=%s: %d override(s) emitted (obs_mode=%s)",
                            zone_id, len(overrides), self._observation_mode,
                        )
                    else:
                        # v4.7.7 A-M1 fix-up: canonical_label_mismatch only
                        # takes precedence when canonical resolution failed
                        # AND the zone_id fallback at line 2723-2724 also
                        # returned empty data. If the fallback succeeded
                        # with non-empty zone_data, the downstream eval ran
                        # against real data and its skip_reason (e.g.,
                        # dwell_pending, home_range_not_configured) is the
                        # legitimate cause — overwriting it with
                        # canonical_label_mismatch would mislead diagnosis.
                        reason = (
                            "canonical_label_mismatch"
                            if _canonical_resolution_failed and not zone_data
                            else skip_reason
                        )
                        if reason:
                            updated_skip_reasons[zone_id] = reason
                except Exception:
                    _LOGGER.warning("DynamicPreset zone=%s: evaluation failed", zone_id, exc_info=True)
                    updated_overrides.setdefault(zone_id, [])
                    updated_skip_reasons[zone_id] = "evaluation_failed"

            # HIGH B3: Only dispatch if overrides actually changed (prevent 864
            # redundant state-writes/day when no bucket has transitioned).
            _prev = self._dynamic_preset_overrides
            self._dynamic_preset_overrides = updated_overrides
            # v4.7.7 B2: persist the per-tick skip reasons so the sensor
            # extra_state_attributes can read them on demand. Replaces the
            # previous tick's snapshot wholesale (no per-zone merge).
            self._dynamic_preset_skip_reasons = updated_skip_reasons

            _changed = set(updated_overrides.keys()) != set(_prev.keys())
            if not _changed:
                for zid, new_ovs in updated_overrides.items():
                    old_ovs = _prev.get(zid, [])
                    if len(new_ovs) != len(old_ovs):
                        _changed = True
                        break
                    for n, o in zip(new_ovs, old_ovs):
                        if (n.cool_low != o.cool_low or n.cool_high != o.cool_high
                                or n.preset != o.preset):
                            _changed = True
                            break
                    if _changed:
                        break

            if _changed:
                try:
                    from homeassistant.helpers.dispatcher import async_dispatcher_send
                    from .signals import SIGNAL_DYNAMIC_PRESET_OVERRIDES_UPDATED
                    async_dispatcher_send(self.hass, SIGNAL_DYNAMIC_PRESET_OVERRIDES_UPDATED)
                except Exception:
                    pass

            # v4.7.9 D2: independent edge detection on the skip_reasons dict.
            # Captures the case where the overrides dict stayed empty between
            # ticks but skip_reason values transitioned (e.g.,
            # dwell_pending -> unknown_bucket for the same zone). Sensor
            # subscribes to BOTH signals; double-fire on tick that mutates
            # both dicts is harmless (sensor's _on_signal is idempotent
            # async_write_ha_state). Bug Class #45 safe — no lambda closure
            # over loop vars; bound module-level dispatcher call.
            _reasons_changed = (
                self._dynamic_preset_skip_reasons_prev != updated_skip_reasons
            )
            # Snapshot AFTER comparison so the next tick's compare is correct.
            # v4.7.9 B-M1 fix-up: skip the dict() copy on no-change ticks
            # (cosmetic CPU/GC saving — the prev snapshot already equals
            # updated_skip_reasons). The copy is required when changed so we
            # don't capture the same reference we assigned to
            # self._dynamic_preset_skip_reasons above.
            if _reasons_changed:
                self._dynamic_preset_skip_reasons_prev = dict(updated_skip_reasons)
                try:
                    from homeassistant.helpers.dispatcher import async_dispatcher_send
                    from .signals import SIGNAL_DPM_SKIP_REASONS_UPDATED
                    async_dispatcher_send(self.hass, SIGNAL_DPM_SKIP_REASONS_UPDATED)
                except Exception as e:
                    # v4.7.9 B-L2 fix-up: log dispatch failures instead of
                    # silently swallowing — silent except masks real wiring
                    # bugs (import path, dispatcher init order).
                    _LOGGER.warning(
                        "DPM skip-reasons signal dispatch failed: %s", e,
                    )

        except Exception:
            _LOGGER.warning("DynamicPreset: _async_evaluate_dynamic_presets failed", exc_info=True)

    def _get_cm_options(self) -> dict:
        """Return current Coordinator Manager options, re-read on every call.

        v4.7.1 fix-up: Bug Class #45 — replaces the stale lambda that captured
        cm_options from the first evaluate tick. This method is passed as
        get_options to DynamicPresetOverrideSource so every evaluate_and_emit
        call reads fresh CONF values (dwell, hysteresis, bucket boundaries).
        """
        try:
            from ..const import DOMAIN as _DOMAIN_KEY, CONF_ENTRY_TYPE, ENTRY_TYPE_COORDINATOR_MANAGER
            for entry in self.hass.config_entries.async_entries(_DOMAIN_KEY):
                if {**entry.data, **entry.options}.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_COORDINATOR_MANAGER:
                    return {**entry.data, **entry.options}
            return {}
        except Exception:
            return {}

    def _get_house_state(self) -> str:
        """Return current house_state string from the canonical source.

        v5.37.0 (House-State Rung 1): the prior implementation read
        ``presence._house_state`` — an attribute that never existed on the
        Presence Coordinator — so this always returned "" and the GUEST
        dynamic-preset reset path (dynamic_preset.py) was unreachable. Read
        from ``CoordinatorManager.house_state`` (the HouseStateMachine's
        StrEnum property), mirroring notification_manager.py:2614-2624.
        Fail-open to "" on any absence so downstream consumers stay safe.
        """
        try:
            from ..const import DOMAIN as _DOMAIN_KEY
            manager = self.hass.data.get(_DOMAIN_KEY, {}).get("coordinator_manager")
            if manager is None:
                return ""
            return str(getattr(manager, "house_state", "") or "")
        except Exception:
            return ""

    def _preheat_soc_gate(self) -> int:
        """SOC the battery must exceed for the HVAC `pre_heat` constraint.

        EC strategy revision b1, operator decision D-4 (REV 3): R2 fills
        winter nights only to the need of the 05:00 window (often 35-50%),
        so the legacy `soc > 50` would leave energy pre-heat dormant. The
        gate is ``min(PREHEAT_SOC_GATE_MAX_PCT, effective_target -
        PREHEAT_SOC_GATE_TARGET_MARGIN_PCT)`` for the off_peak target
        window: pre-heat runs when the battery holds what the window needs.
        Buffer-need switch OFF (or no effective target) → exactly the legacy
        50. Reads the decision tick's stamp (`_display_buffer_target`), never
        re-derives. HVAC-side: HVAC_ARCHITECTURE_STATE_OF_PLAY.md header
        entry 2026-12-01.
        """
        from .energy_const import (
            PREHEAT_SOC_GATE_MAX_PCT,
            PREHEAT_SOC_GATE_TARGET_MARGIN_PCT,
        )
        if not self._battery._buffer_need_enabled:
            return int(PREHEAT_SOC_GATE_MAX_PCT)
        # Review A-L4 / B-L1: byte-identical to develop unless the target
        # the last tick acted on was actually need-sized.
        if getattr(self._battery, "_buffer_need_source", None) != "need":
            return int(PREHEAT_SOC_GATE_MAX_PCT)
        eff = self._battery._display_buffer_target()
        if eff is None:
            return int(PREHEAT_SOC_GATE_MAX_PCT)
        return min(
            int(PREHEAT_SOC_GATE_MAX_PCT),
            int(eff) - int(PREHEAT_SOC_GATE_TARGET_MARGIN_PCT),
        )

    def _update_hvac_constraint(self, tou_period: str) -> None:
        """Determine HVAC constraint mode based on TOU, SOC, weather, and import.

        v3.9.0-E6: Full implementation with configurable offsets, pre_heat, shed,
        max_runtime_minutes, and auto-learned load shedding threshold.
        """
        soc = self._battery.battery_soc or 0
        solar_class = self._battery.classify_solar_day()
        reason = ""
        forecast_high = self._cached_forecast_high
        forecast_low = self._cached_forecast_low

        # HVAC post-peak coast release — mirror of the v4.7.29 battery fix.
        # Summer mid_peak is a bracketed period (pre-peak / peak / post-peak).
        # Coasting is correct PRE-peak (let temp drift to save before the
        # expensive peak) but wasteful POST-peak: off_peak is imminent (cheap
        # cooling) and the battery is discharging (v4.7.29), so release to normal
        # and let comfort recover. Shoulder/winter mid_peak IS the top rate
        # (no peak is ever ahead), so they must keep coasting — hence the
        # season gate. Short-circuits on non-mid_peak so the hour-walk only
        # runs when relevant.
        summer_post_peak_midpeak = (
            tou_period == "mid_peak"
            and self._tou.get_season() == "summer"
            and not self._tou.peak_ahead_before_offpeak()
        )

        # Determine constraint mode (priority order: shed > coast > pre_heat > normal).
        # NOTE: the legacy off-peak `pre_cool` mode was retired 2026-09-18
        # (phase-blind, inert-except-harmful — its only live effect was to
        # BLOCK Path A surplus-banking via the mode!=normal gate). The
        # off_peak+low-SOC+good-solar window now falls through to `normal`
        # so Path A is eligible. The DISTINCT capability the branch was
        # reaching for (anticipatory off-peak GRID pre-cool for hot-forecast
        # + low-morning-SOC days, which Path A's surplus-only trigger does
        # NOT cover) is preserved on card EC-GRID-ANTICIPATORY-PRECOOL-GAP-1.
        if getattr(self, "_rate_plan_none", False) is True:
            # WIGTON-EVSE-EVIQO-1 Table C (INV-2b): no rate plan → publish the
            # NEUTRAL constraint — the same values as the `normal` arm below
            # (mode normal, offset 0.0, max_runtime None) — so nothing
            # downstream coasts / sheds / pre-heats on a PEC period the house
            # does not have. Constant, so the change-gate publishes it once.
            self._hvac_constraint_mode = "normal"
            self._hvac_constraint_offset = 0.0
            reason = "no rate plan configured"
        elif (
            tou_period == "peak"
            and soc < 20
            and self._load_shedding_enabled
            and self._load_shedding_active_level > 0
        ):
            self._hvac_constraint_mode = "shed"
            self._hvac_constraint_offset = self._constraint_shed_offset
            reason = f"peak TOU, low SOC ({soc}%), active load shedding"
        elif tou_period == "peak":
            self._hvac_constraint_mode = "coast"
            self._hvac_constraint_offset = self._constraint_coast_offset
            reason = "peak TOU period"
        elif (
            tou_period == "mid_peak"
            and solar_class in ("poor", "very_poor")
            and not summer_post_peak_midpeak
        ):
            self._hvac_constraint_mode = "coast"
            self._hvac_constraint_offset = self._constraint_coast_offset - 1.0
            reason = "mid-peak poor solar"
        elif (
            tou_period == "off_peak"
            and forecast_low is not None
            and forecast_low < self._preheat_temp_threshold
            and soc > self._preheat_soc_gate()
        ):
            self._hvac_constraint_mode = "pre_heat"
            self._hvac_constraint_offset = self._constraint_preheat_offset
            reason = f"off-peak pre-heat (forecast low {forecast_low:.0f}F < {self._preheat_temp_threshold:.0f}F)"
        else:
            self._hvac_constraint_mode = "normal"
            self._hvac_constraint_offset = 0.0
            reason = "normal conditions"

        self._hvac_constraint_reason = reason

        # Compute max_runtime_minutes from time remaining in current period
        max_runtime = None
        if self._hvac_constraint_mode in ("coast", "shed"):
            transition = self._tou.get_next_transition()
            hours_until = transition.get("hours_until", 0)
            max_runtime = int(hours_until * 60)
        # HVAC-PRECOOL-NO-CONSTRAINT-POST-BOOT-1: stash so the pull helper
        # rebuilds the identical payload.
        self._hvac_constraint_max_runtime = max_runtime

        # Fire dispatcher signal on constraint change
        constraint_key = (
            f"{self._hvac_constraint_mode}:{self._hvac_constraint_offset}:{max_runtime}"
        )
        if constraint_key != self._last_published_constraint:
            self._last_published_constraint = constraint_key
            # v4.6.9 D3: Record HVAC constraint change in decision buffer.
            self._record_decision(
                action=f"hvac_constraint_{self._hvac_constraint_mode}",
                reason=reason,
                target_entity=None,
            )
            from .signals import SIGNAL_ENERGY_CONSTRAINT
            from homeassistant.helpers.dispatcher import async_dispatcher_send

            constraint = self._build_energy_constraint()
            async_dispatcher_send(
                self.hass, SIGNAL_ENERGY_CONSTRAINT, constraint
            )
            _LOGGER.info(
                "Energy: Published HVAC constraint mode=%s offset=%.1f "
                "max_runtime=%s reason=%s",
                self._hvac_constraint_mode,
                self._hvac_constraint_offset,
                max_runtime,
                reason,
            )

    def _build_energy_constraint(self):
        """Build an EnergyConstraint payload from CURRENT constraint state.

        HVAC-PRECOOL-NO-CONSTRAINT-POST-BOOT-1: single source of truth for the
        EnergyConstraint shape. Both the dispatch site in
        `_update_hvac_constraint` and the producer-owned pull helper
        `current_energy_constraint` call this so the payload cannot drift.
        """
        from .signals import EnergyConstraint

        try:
            soc = self._battery.battery_soc or 0
        except Exception:
            soc = 0
        try:
            solar_class = self._battery.classify_solar_day()
        except Exception:
            # A-LOW: EnergyConstraint.solar_class is str (default ""),
            # not Optional[str] — align exception path with
            # classify_solar_day's own "unknown" convention.
            solar_class = "unknown"
        return EnergyConstraint(
            mode=self._hvac_constraint_mode,
            setpoint_offset=self._hvac_constraint_offset,
            occupied_only=True,
            max_runtime_minutes=self._hvac_constraint_max_runtime,
            fan_assist=(self._hvac_constraint_mode in ("coast", "shed")),
            reason=self._hvac_constraint_reason,
            solar_class=solar_class,
            forecast_high_temp=self._cached_forecast_high,
            soc=soc if soc > 0 else None,
            # v4.7.x Cycle A: apparent-temp alongside raw_high (Bug #37 — additive)
            apparent_forecast_high_temp=self._cached_apparent_forecast_high,
        )

    def current_energy_constraint(self):
        """Return the current EnergyConstraint payload for producer-owned pull.

        HVAC-PRECOOL-NO-CONSTRAINT-POST-BOOT-1: `async_dispatcher_send` is
        fire-and-forget with no replay. EC's async_setup fires the boot
        decision cycle BEFORE HVAC subscribes, so HVAC misses the initial
        `normal` constraint dispatch and the change-gate then suppresses
        re-emits until the mode changes (evening coast). HVAC pulls this at
        the end of its own async_setup to seed itself with the current
        payload — ordering-proof and idempotent with any later signal.
        """
        return self._build_energy_constraint()

    def _update_energy_situation(self, tou_period: str) -> None:
        """Assess overall energy situation."""
        from homeassistant.util import dt as dt_util

        if self.load_shedding_active:
            self._energy_situation = "constrained"
        elif above_bottom_rate(
            getattr(self, "_tou", None),
            season_at(getattr(self, "_tou", None), dt_util.now()),
            tou_period,
        ):
            # EC leftovers D4: the PASSED period above the season's bottom
            # rate (literal fallback when it cannot be ranked).
            self._energy_situation = "optimizing"
        else:
            self._energy_situation = "normal"

    def _update_load_shedding(self, tou_period: str) -> None:
        """Evaluate and cascade load shedding based on sustained grid import.

        v3.9.0-E6: Monitors grid import during peak/mid-peak. When sustained
        import exceeds threshold for configured duration, progressively sheds
        loads in priority order: pool -> EV -> smart_plugs -> hvac (coast).

        Threshold auto-learns from historical 90th percentile peak import
        after 30 days of data.
        """
        if (
            getattr(self, "_rate_plan_none", False) is True
            and getattr(self, "_battery_configured", True) is False
            and not self._hazard_shed_held_no_rate_plan()
        ):
            # Battery-absent only (review fix-up 2: a battery house whose
            # `rate_file` failed closed keeps the pre-cycle path; its EVSE /
            # plug commands are still dropped by the backstop, and no own
            # release can turn a charger on mid grid-charge). A safety-hazard
            # shed is exempt while held (`_hazard_shed_held_no_rate_plan`).
            # WIGTON-EVSE-EVIQO-1 fix-up (Review A #1 / B #3): load shedding
            # is rate-driven actuation (pool / EV / plug sheds), so under rate
            # plan `none` it never sheds and books no `_paused_by_load_shed`.
            # A tier still active (restored from the DB after the plan was
            # switched to `none`) is released FIRST through the existing
            # restore path; its EV / plug turn_on is URA releasing its own
            # earlier shed, so it goes out through `_dispatch_own_release`.
            if self._load_shedding_active_level > 0:
                self._release_all_active_tiers(
                    reason="no_rate_plan", own_release=True,
                )
            self._load_shedding_active_level = 0
            self._sustained_import_readings.clear()
            return
        if (
            getattr(self, "_rate_plan_none", False) is True
            and getattr(self, "_battery_configured", True) is False
        ):
            # Hazard shed held under `none`: hold every tier as shed, no
            # rate-driven escalation or release (the PEC period is not this
            # house's). Released by the branch above once the hold expires.
            return
        if not self._load_shedding_enabled:
            # B-CRIT-1 fix-up: disabling load-shedding mid-shed must
            # release all active tiers (defer-checks honor manual-off /
            # other owners) before zeroing the level, else
            # `_paused_by_load_shed` strands devices off permanently.
            if self._load_shedding_active_level > 0:
                self._release_all_active_tiers(reason="disabled")
            self._load_shedding_active_level = 0
            self._sustained_import_readings.clear()
            return

        # Only shed above the season's bottom rate (EC leftovers D4: ranks
        # the PASSED period; literal peak/mid_peak fallback when unrankable).
        from homeassistant.util import dt as dt_util

        _tou = getattr(self, "_tou", None)
        if not above_bottom_rate(
            _tou, season_at(_tou, dt_util.now()), tou_period,
        ):
            # B-CRIT-1 fix-up: period flip peak/mid_peak → off_peak must
            # iterate active tiers and call `_execute_shed_action(activate=
            # False)` for each — without this, D1's `_paused_by_load_shed`
            # claims are never cleared (the de-escalate path only runs in
            # peak/mid_peak), and the off-peak resume that USED to rescue
            # the device is now suppressed by D1's deference. Net pre-cycle:
            # MORE stranded devices than before.
            if self._load_shedding_active_level > 0:
                _LOGGER.info("Energy: Load shedding released (off-peak)")
                self._release_all_active_tiers(reason="off_peak")
            self._load_shedding_active_level = 0
            self._sustained_import_readings.clear()
            return

        # Read current grid import
        # v4.5.0 unit-consistency: use net_power_w which normalizes
        # firmware kW/W variants. Pre-v4.5.0, the raw `net_power` divided
        # by 1000 silently broke load-shedding thresholding when Envoy
        # firmware reported in kW.
        #
        # M6 (Pass-2 P2B-HIGH-1): exclude the battery's own grid-charge
        # power from the load-shedding import reading. D1b attain may
        # charge during mid_peak (state-matrix invariant change); the
        # ~16 kW battery draw would otherwise trip load shedding to
        # shed pool/EV/plugs/HVAC even though the actual house+EV draw is
        # under threshold. Reuse the same battery-exclusion math the
        # attainability grid-import guard uses (max(0, battery_power)).
        snap = self._battery._effective_import_kw()
        if snap is None:
            # ENVOY-PRODUCTION-STALE-1 D4-G (clean-core fix-up 3): drain
            # the sustained-import deque on a stale snap so a stitched-run
            # false escalation on the trailing edge cannot form
            # (pre-outage over-cap readings + post-outage over-cap
            # readings would otherwise sum to a fake sustained run).
            # Existing shed set intact — this only affects the escalation
            # window bookkeeping.
            if self._sustained_import_readings:
                _LOGGER.info(
                    "Load-shed: effective_import stale — draining "
                    "_sustained_import_readings; shed set held",
                )
                self._sustained_import_readings.clear()
            return
        # snap = (effective_kw, net_kw, battery_charge_kw). Use effective
        # — net minus battery charge — clamped at 0.
        effective_kw, _net_kw, _batt_charge_kw = snap
        import_kw = max(effective_kw, 0.0)

        # Record for history (auto-learning)
        if tou_period == "peak" and import_kw > 0:
            self._peak_import_history.append(import_kw)
            self._peak_import_dirty = True
            # v3.13.2: Feed MetricBaseline for z-score threshold
            self._peak_import_baseline.update(import_kw)
            # Keep 30 days worth (at 5-min intervals during 4hr peak = ~48/day * 30)
            if len(self._peak_import_history) > 1500:
                self._peak_import_history = self._peak_import_history[-1500:]

        # Determine effective threshold
        threshold = self._get_effective_shedding_threshold()

        # Track sustained import
        self._sustained_import_readings.append(import_kw)
        readings_needed = max(
            1,
            self._load_shedding_sustained_minutes // self._decision_interval,
        )
        # Keep only the window we need
        if len(self._sustained_import_readings) > readings_needed:
            self._sustained_import_readings = self._sustained_import_readings[
                -readings_needed:
            ]

        # Check if sustained: all readings in window exceed threshold
        if len(self._sustained_import_readings) >= readings_needed:
            sustained = all(
                r >= threshold for r in self._sustained_import_readings
            )
        else:
            sustained = False

        if sustained and self._load_shedding_active_level < len(LOAD_SHEDDING_PRIORITY):
            # Escalate one level
            self._load_shedding_active_level += 1
            shed_target = LOAD_SHEDDING_PRIORITY[self._load_shedding_active_level - 1]
            _LOGGER.warning(
                "Energy: Load shedding escalated to level %d — shedding %s "
                "(sustained import %.1f kW > threshold %.1f kW for %d min)",
                self._load_shedding_active_level,
                shed_target,
                import_kw,
                threshold,
                self._load_shedding_sustained_minutes,
            )
            # Execute the actual shed action
            self._execute_shed_action(shed_target, activate=True)
            # v4.6.9 D3: Record load shedding escalation in decision buffer.
            self._record_decision(
                action="load_shed_escalate",
                reason=(
                    f"Load shedding escalated to level {self._load_shedding_active_level} "
                    f"(shedding {shed_target}, import {import_kw:.1f} kW > {threshold:.1f} kW)"
                ),
                target_entity=None,
            )
            # Activity log: load shedding escalation
            from ..const import DOMAIN
            activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")
            if activity_logger:
                self.hass.async_create_task(
                    activity_logger.log(
                        coordinator="energy",
                        action="load_shed_escalate",
                        description=f"Load shedding escalated to level {self._load_shedding_active_level} (shedding {shed_target})",
                        importance="notable",
                        details={
                            "level": self._load_shedding_active_level,
                            "target": shed_target,
                            "import_kw": round(import_kw, 2),
                            "threshold_kw": round(threshold, 2),
                        },
                    )
                )
            # Clear readings to require another sustained window for next escalation
            self._sustained_import_readings.clear()
        elif (
            not sustained
            and self._load_shedding_active_level > 0
            and len(self._sustained_import_readings) >= readings_needed
        ):
            # v3.15.0: Grace period after restore — let readings buffer refill
            if self._load_shedding_grace_cycles > 0:
                self._load_shedding_grace_cycles -= 1
                return
            # Full window of below-threshold readings — de-escalate one level
            released = LOAD_SHEDDING_PRIORITY[self._load_shedding_active_level - 1]
            self._execute_shed_action(released, activate=False)
            self._load_shedding_active_level -= 1
            if self._load_shedding_active_level == 0:
                _LOGGER.info("Energy: Load shedding fully released")
            else:
                _LOGGER.info(
                    "Energy: Load shedding de-escalated to level %d (released %s)",
                    self._load_shedding_active_level, released,
                )
            # Activity log: load shedding de-escalation
            from ..const import DOMAIN
            activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")
            if activity_logger:
                desc = (
                    "Load shedding fully released"
                    if self._load_shedding_active_level == 0
                    else f"Load shedding de-escalated to level {self._load_shedding_active_level} (released {released})"
                )
                self.hass.async_create_task(
                    activity_logger.log(
                        coordinator="energy",
                        action="load_shed_release",
                        description=desc,
                        importance="notable",
                        details={
                            "level": self._load_shedding_active_level,
                            "released": released,
                        },
                    )
                )

    def _release_all_active_tiers(
        self, *, reason: str, own_release: bool = False,
    ) -> None:
        """Release every currently-active load-shed tier (top-down).

        load-shedding-correctness fix-up B-CRIT-1: shared helper for the
        off-peak short-circuit, the disabled short-circuit, and any other
        early-zero path. Iterates active tiers in REVERSE escalation order
        (highest tier first, mirroring the per-tick de-escalation order)
        and calls `_execute_shed_action(target, activate=False)` for each
        — `_execute_shed_action` already honors manual-off / other-owner
        precedence, so we don't duplicate that logic here.
        """
        level = self._load_shedding_active_level
        if level <= 0:
            return
        # Release from highest active tier down to tier 1.
        for tier_index in range(level - 1, -1, -1):
            try:
                target = LOAD_SHEDDING_PRIORITY[tier_index]
            except IndexError:
                continue
            try:
                if own_release:
                    # WIGTON-EVSE-EVIQO-1: rate plan `none` release (see
                    # `_update_load_shedding`); kwarg passed only then so
                    # the pre-cycle call shape is unchanged.
                    self._execute_shed_action(
                        target, activate=False, own_release=True,
                    )
                else:
                    self._execute_shed_action(target, activate=False)
            except Exception as e:  # noqa: BLE001 — defensive
                _LOGGER.warning(
                    "Energy: load-shed bulk-release of %s failed (%s) — "
                    "continuing remaining tiers (reason=%s)",
                    target, e, reason,
                )
        _LOGGER.info(
            "Energy: released %d load-shed tiers (reason=%s)", level, reason,
        )

    def _execute_shed_action(
        self, target: str, activate: bool, own_release: bool = False,
    ) -> None:
        """Execute or release a load shedding action for the given target.

        Uses the subsystem controllers' action pattern — generates service call
        specs and executes them through _execute_service_action.

        load-shedding-correctness D1 + D3:
          * EV and smart-plug shed branches now mutate the dedicated
            `_paused_by_load_shed` set on each controller (not the
            TOU-shared `_paused_by_us`). The activate path is a proactive
            claim when the device is already off (mirrors v5.3.9 arbitrage
            claim-when-off).
          * Release defers to ANY other pause-owner that still claims
            the device (TOU, drain, fill-priority, grid-cap, arbitrage).
            For EVs this preserves DURABLE EV PHILOSOPHY (never resume
            an EV the battery-drain path wants paused).
          * Plug release respects operator-manual-off via the existing
            per-device ``_load_shed_was_on_at_shed`` map (fix-up
            C-HIGH-1; the prior `_pause_dispatch_ts` infra was written
            but never read — replaced).
          * Pool release discards `_original_speed` if the live speed
            no longer equals POOL_REDUCED_SPEED — operator-changed mid-
            shed wins.
        """
        actions: list[dict[str, Any]] = []
        # Tracks per-call release reason (consumed by D4 status surface).
        release_reason: str | None = None

        if target == "pool":
            from .energy_pool import POOL_REDUCED_SPEED, POOL_STATE_REDUCED, POOL_STATE_NORMAL
            if not self._pool._speed_entity:
                # EC-HOUSE-ENTITY-DEFAULTS-1 fix-up: no pool speed role
                # configured (2nd install) — nothing to shed or release;
                # never emit a write with no target.
                pass
            elif activate:
                current = self._pool.current_speed
                if current is not None and current > POOL_REDUCED_SPEED:
                    if self._pool._original_speed is None:
                        self._pool._original_speed = current
                    actions.append({
                        "service": "number.set_value",
                        "target": self._pool._speed_entity,
                        "data": {"value": POOL_REDUCED_SPEED},
                    })
                    self._pool._state = POOL_STATE_REDUCED
            else:
                if self._pool._original_speed is not None:
                    # D3: manual-speed-change-wins. If live current_speed
                    # differs from the value we set during shed
                    # (POOL_REDUCED_SPEED), the operator overrode us —
                    # do NOT restore the stale `_original_speed`.
                    current = self._pool.current_speed
                    if current is not None and current != POOL_REDUCED_SPEED:
                        _LOGGER.info(
                            "Energy: Load shed pool release — respecting manual "
                            "speed change (live=%s != reduced=%s); "
                            "discarding stale original_speed",
                            current, POOL_REDUCED_SPEED,
                        )
                        self._pool._original_speed = None
                        self._pool._state = POOL_STATE_NORMAL
                        release_reason = "respect_manual_speed_change"
                    else:
                        actions.append({
                            "service": "number.set_value",
                            "target": self._pool._speed_entity,
                            "data": {"value": self._pool._original_speed},
                        })
                        self._pool._original_speed = None
                        self._pool._state = POOL_STATE_NORMAL
                        release_reason = release_reason or "auto"
        elif target == "ev":
            for evse_id, config in self._ev._evse.items():
                switch_entity = config.get("switch", "")
                if not switch_entity:
                    continue
                if activate:
                    state = self._ev._get_evse_state(evse_id)
                    if evse_id in self._ev._paused_by_load_shed:
                        # B-HIGH-2 fix-up: idempotency that respects
                        # operator manual-resume mid-shed. If we claimed
                        # the EVSE but live state is ON, the operator
                        # turned it back on — re-issue the shed action
                        # rather than blind-skipping (the prior code
                        # left the EVSE charging through peak).
                        if state["is_on"]:
                            actions.append({
                                "service": "switch.turn_off",
                                "target": switch_entity,
                                "data": {},
                            })
                            # Refresh was_on_at_shed: it WAS on at this
                            # (re-)claim. Release should restore.
                            self._ev._load_shed_was_on_at_shed[evse_id] = True
                            _LOGGER.info(
                                "Energy: Load shed re-claim EV %s "
                                "(operator-resumed mid-shed; turn_off)",
                                evse_id,
                            )
                        continue
                    if state["is_on"]:
                        actions.append({
                            "service": "switch.turn_off",
                            "target": switch_entity,
                            "data": {},
                        })
                        self._ev._paused_by_load_shed.add(evse_id)
                        # C-HIGH-1 fix-up: record live-state authority for
                        # release (was-on → eligible to be restored).
                        self._ev._load_shed_was_on_at_shed[evse_id] = True
                        _LOGGER.info(
                            "Energy: Load shed claim EV %s (turn_off)",
                            evse_id,
                        )
                    else:
                        # Proactive claim — switch already off (e.g. TOU
                        # holds it OR operator had it off). Record
                        # was_on_at_shed=False so release will NOT turn
                        # it on (manual-OFF respected by construction).
                        self._ev._paused_by_load_shed.add(evse_id)
                        self._ev._load_shed_was_on_at_shed[evse_id] = False
                        _LOGGER.debug(
                            "Energy: Load shed proactive-claim EV %s "
                            "(already off; peer owner; was_on=False)",
                            evse_id,
                        )
                else:
                    if evse_id in self._ev._paused_by_load_shed:
                        # Discard our claim first.
                        self._ev._paused_by_load_shed.discard(evse_id)
                        was_on_at_shed = self._ev._load_shed_was_on_at_shed.pop(
                            evse_id, False,
                        )
                        # Defer to any other pause-owner still claiming
                        # the device (DURABLE EV PHILOSOPHY includes
                        # `_paused_by_battery_drain`). Mirrors v5.3.9
                        # arbitrage release precedence (`:1387-1396`).
                        if (
                            evse_id in self._ev._paused_by_battery_drain
                            or evse_id in self._ev._paused_by_fill_priority
                            or evse_id in self._ev._paused_by_grid_cap
                            or evse_id in self._ev._paused_by_arbitrage
                            or evse_id in self._ev._paused_by_us
                            # D-HIGH-1 (Batch 2): blind-window guard peer.
                            # Load-shed release must NOT turn the EVSE on
                            # while the guard still claims it (Envoy blind
                            # + reserve unverifiable => blind ensure-on).
                            or evse_id in self._ev._paused_by_blind_window
                        ):
                            _LOGGER.info(
                                "Energy: Load shed release EV %s — deferring "
                                "to other pause owner",
                                evse_id,
                            )
                            release_reason = release_reason or "deferred_to_other_owner"
                            continue
                        # C-HIGH-1 fix-up: manual-OFF wins by construction.
                        # If the EVSE wasn't on when we shed it, the device
                        # was either operator-off or TOU-off; do NOT turn
                        # it on at release.
                        if not was_on_at_shed:
                            _LOGGER.info(
                                "Energy: Load shed release EV %s — was off "
                                "at shed-time (manual-OFF / TOU-off), "
                                "not turning on",
                                evse_id,
                            )
                            release_reason = release_reason or "respect_manual_off"
                            continue
                        # Idempotency / safety: if the switch is already
                        # on (manual restore by operator), do not re-issue.
                        state = self._ev._get_evse_state(evse_id)
                        if state["is_on"]:
                            release_reason = release_reason or "auto"
                            continue
                        # Untrusted SOC (scope "all"): no restore. The shed
                        # claim is already dropped, so this is NOT sticky —
                        # the car stays off until an ensure-on/release path
                        # starts it under trusted SOC.
                        from .energy_pool import _soc_untrusted_start_refused
                        if _soc_untrusted_start_refused(
                            self._ev, evse_id, "ev", "load_shed_release",
                        ):
                            release_reason = release_reason or "soc_untrusted"
                            continue
                        actions.append({
                            "service": "switch.turn_on",
                            "target": switch_entity,
                            "data": {},
                        })
                        release_reason = release_reason or "auto"
        elif target == "smart_plugs":
            for entity_id in self._smart_plugs._plugs:
                state = self.hass.states.get(entity_id)
                if state is None:
                    continue
                if activate:
                    if entity_id in self._smart_plugs._paused_by_load_shed:
                        # B-HIGH-2 fix-up: re-shed an operator-resumed plug
                        # rather than blind-skip. The plug is in our set
                        # but live state is ON — the prior code left it
                        # drawing through peak shed.
                        if state.state == "on":
                            actions.append({
                                "service": "switch.turn_off",
                                "target": entity_id,
                                "data": {},
                            })
                            self._smart_plugs._load_shed_was_on_at_shed[entity_id] = True
                            _LOGGER.info(
                                "Energy: Load shed re-claim plug %s "
                                "(operator-resumed mid-shed; turn_off)",
                                entity_id,
                            )
                        continue
                    if state.state == "on":
                        actions.append({
                            "service": "switch.turn_off",
                            "target": entity_id,
                            "data": {},
                        })
                        self._smart_plugs._paused_by_load_shed.add(entity_id)
                        # C-HIGH-1 fix-up: live-state authority. The dead
                        # `_pause_dispatch_ts` / `_observed_off_since_pause`
                        # writes the prior code emitted were never read on
                        # the release path — removed.
                        self._smart_plugs._load_shed_was_on_at_shed[entity_id] = True
                        _LOGGER.info(
                            "Energy: Load shed claim plug %s (turn_off)",
                            entity_id,
                        )
                    else:
                        # Proactive claim — already off (operator-off, or
                        # TOU-off). Record was_on_at_shed=False so release
                        # honors manual-OFF by construction.
                        self._smart_plugs._paused_by_load_shed.add(entity_id)
                        self._smart_plugs._load_shed_was_on_at_shed[entity_id] = False
                        _LOGGER.debug(
                            "Energy: Load shed proactive-claim plug %s "
                            "(already off; peer owner; was_on=False)",
                            entity_id,
                        )
                else:
                    if entity_id in self._smart_plugs._paused_by_load_shed:
                        # Discard our claim.
                        self._smart_plugs._paused_by_load_shed.discard(entity_id)
                        was_on_at_shed = self._smart_plugs._load_shed_was_on_at_shed.pop(
                            entity_id, False,
                        )
                        # Defer to other owners.
                        if (
                            entity_id in self._smart_plugs._paused_by_battery_drain
                            or entity_id in self._smart_plugs._paused_by_fill_priority
                            or entity_id in self._smart_plugs._paused_by_us
                        ):
                            _LOGGER.info(
                                "Energy: Load shed release plug %s — "
                                "deferring to other pause owner",
                                entity_id,
                            )
                            release_reason = release_reason or "deferred_to_other_owner"
                            continue
                        # C-HIGH-1 fix-up: manual-OFF wins by construction.
                        # Only restore plugs that were ON when we shed them.
                        # A proactive claim of an already-off plug (operator-
                        # off pre-shed, or manual-off-during-shed at claim
                        # time) must NOT be turned on at release.
                        if not was_on_at_shed:
                            _LOGGER.info(
                                "Energy: Load shed release plug %s — was off "
                                "at shed-time (manual-OFF / TOU-off), "
                                "not turning on",
                                entity_id,
                            )
                            release_reason = release_reason or "respect_manual_off"
                            continue
                        is_on_now = state.state == "on"
                        from .energy_pool import _soc_untrusted_start_refused
                        if not is_on_now and _soc_untrusted_start_refused(
                            self._smart_plugs, entity_id, "plug",
                            "load_shed_release",
                        ):
                            # Untrusted SOC: no restore (not sticky; see EV).
                            release_reason = release_reason or "soc_untrusted"
                            continue
                        if not is_on_now:
                            # We shed it ON→OFF and live state is still off
                            # → restore.
                            actions.append({
                                "service": "switch.turn_on",
                                "target": entity_id,
                                "data": {},
                            })
                            release_reason = release_reason or "auto"
                        else:
                            # Live state is ON — operator manually re-enabled
                            # mid-shed. Idempotently skip; record reason.
                            _LOGGER.info(
                                "Energy: Load shed release plug %s — "
                                "respecting operator manual-on (state=on)",
                                entity_id,
                            )
                            release_reason = release_reason or "respect_manual_off"
        elif target == "hvac":
            # HVAC shedding is handled via the constraint signal (shed mode),
            # not by direct service calls. _update_hvac_constraint publishes
            # the shed constraint when _load_shedding_active_level > 0.
            pass

        for action_spec in actions:
            if own_release and not activate:
                # WIGTON-EVSE-EVIQO-1: releasing URA's own shed under rate
                # plan `none` (the backstop would drop an EVSE / plug turn_on).
                self.hass.async_create_task(self._dispatch_own_release(
                    action_spec, reason="load_shed_release",
                ))
            else:
                self.hass.async_create_task(self._execute_service_action(action_spec))
        if actions:
            _LOGGER.info(
                "Energy: Load shed %s — %s (%d actions)",
                "activated" if activate else "released", target, len(actions),
            )

        # load-shedding-correctness D4: record release reason + activity log.
        if not activate and release_reason is not None:
            self._last_release_reason = release_reason
            if release_reason in (
                "respect_manual_off",
                "respect_manual_speed_change",
                "deferred_to_other_owner",
            ):
                try:
                    activity_logger = self.hass.data.get(
                        _DOMAIN, {},
                    ).get("activity_logger")
                except Exception:  # noqa: BLE001 — defensive
                    activity_logger = None
                if activity_logger:
                    self.hass.async_create_task(
                        activity_logger.log(
                            coordinator="energy",
                            action="load_shed_release_" + release_reason,
                            description=(
                                f"Load shed release for {target}: "
                                f"{release_reason}"
                            ),
                            importance="notable",
                            details={
                                "target": target,
                                "reason": release_reason,
                                "level": self._load_shedding_active_level,
                            },
                        )
                    )

    def _get_effective_shedding_threshold(self) -> float:
        """Return the effective load shedding threshold.

        v3.13.2: In 'auto' mode, uses MetricBaseline z-score (mean + 2*std)
        after 300+ samples (~5 hours of peak data). Falls back to 90th
        percentile with 30+ days, then fixed threshold.
        """
        if self._load_shedding_mode == LOAD_SHEDDING_MODE_AUTO:
            # Prefer z-score threshold (mean + 2*std) with enough baseline data
            if self._peak_import_baseline.sample_count >= 300:
                self._learned_threshold_kw = (
                    self._peak_import_baseline.mean + 2 * self._peak_import_baseline.std
                )
                return self._learned_threshold_kw
            # Fall back to 90th percentile with 30+ days of history
            if len(self._peak_import_history) >= LOAD_SHEDDING_AUTO_MIN_DAYS * 10:
                sorted_readings = sorted(self._peak_import_history)
                idx = int(len(sorted_readings) * LOAD_SHEDDING_AUTO_PERCENTILE / 100)
                self._learned_threshold_kw = sorted_readings[min(idx, len(sorted_readings) - 1)]
                return self._learned_threshold_kw
        return self._load_shedding_threshold_kw

    def _arm_outage_ledger(self) -> None:
        """EC-OUTAGE-LEDGER D-L2(i): arm the cloud sweep; never raises."""
        ledger = getattr(self, "_outage_ledger", None)
        if ledger is None:
            return
        try:
            ledger.arm()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("outage ledger arm failed", exc_info=True)
        if getattr(self, "_write_verifier", None) is None:
            _LOGGER.debug(
                "outage ledger: no write verifier, grid_enabled leg inert",
            )

    def _outage_local_readings(self) -> dict[str, bool | None]:
        """Local corroboration readings, True = off-grid, None = unknown.

        * grid_enabled switch via `WriteVerifier._grid_outage_active`
          (inert when the verifier is absent).
        * Enpower grid_status binary sensor, the sibling of the resolved
          grid_enabled entity on the same Enpower device
          (`switch.enpower_<sn>_grid_enabled` ->
          `binary_sensor.enpower_<sn>_grid_status`); "off" = off-grid.
        `sensor.iq_gateway_hacs_grid_mode` is deliberately NOT read (P4).
        """
        out: dict[str, bool | None] = {}
        battery = getattr(self, "_battery", None)
        verifier = getattr(self, "_write_verifier", None)
        if verifier is not None and battery is not None:
            try:
                out["grid_enabled"] = verifier._grid_outage_active(battery)  # noqa: SLF001
            except Exception:  # noqa: BLE001
                out["grid_enabled"] = None
        try:
            from .energy_const import DEFAULT_GRID_ENABLED_ENTITY
            eid = battery._get_entity(  # noqa: SLF001
                "grid_enabled", DEFAULT_GRID_ENABLED_ENTITY,
            ) if battery is not None else None
        except Exception:  # noqa: BLE001
            eid = None
        if (
            isinstance(eid, str)
            and eid.startswith("switch.")
            and eid.endswith("_grid_enabled")
        ):
            gs = (
                "binary_sensor." + eid[len("switch."):-len("_grid_enabled")]
                + "_grid_status"
            )
            st = self.hass.states.get(gs)
            if st is None or st.state not in ("on", "off"):
                out[gs] = None
            else:
                out[gs] = st.state == "off"
        return out

    def _outage_ledger_tick(self) -> None:
        """EC-OUTAGE-LEDGER per-tick hook (called from `_decision_cycle_body`
        right after `determine_mode`). Pure reads; never raises."""
        ledger = getattr(self, "_outage_ledger", None)
        battery = getattr(self, "_battery", None)
        if ledger is None or battery is None:
            return
        try:
            from datetime import datetime
            from homeassistant.util import dt as dt_util
            now = dt_util.now()
            alerts = None
            nws_entity = None
            try:
                nws_entity = battery._inclement_config().get(  # noqa: SLF001
                    "nws_alerts_entity",
                ) or None
                alerts = battery._read_nws_alerts(nws_entity or "")  # noqa: SLF001
            except Exception:  # noqa: BLE001
                alerts = None
            dec = getattr(battery, "_last_inclement_decision", None)
            dec_at = getattr(battery, "_last_inclement_decision_at", None)
            age_s = None
            if isinstance(dec_at, datetime):
                try:
                    age_s = round((now - dec_at).total_seconds(), 1)
                except Exception:  # noqa: BLE001
                    age_s = None
            try:
                soc = battery.battery_soc
            except Exception:  # noqa: BLE001
                soc = None
            # Stage E §4.1: the ledger's `ura_class` goes through the same
            # operator selection overlay as the decision (live CM options).
            selection = None
            try:
                from .inclement import build_selection
                selection = build_selection(self._get_cm_options())
            except Exception:  # noqa: BLE001
                selection = None
            ledger.record_tick(
                now=now,
                alerts=alerts,
                nws_entity=nws_entity,
                decision=dec,
                decision_age_s=age_s,
                soc=soc,
                local_readings=self._outage_local_readings(),
                selection=selection,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("outage ledger tick failed", exc_info=True)

    def _inclement_rows_tick(self) -> None:
        """EC storm Stage B: write the battery's queued ``inclement_code_drift``
        / ``inclement_memory_cleared`` rows through the outage ledger's
        fire-and-forget writer (retained by ACTIVITY_LEDGER_RETAINED_ACTIONS).
        Never raises."""
        battery = getattr(self, "_battery", None)
        ledger = getattr(self, "_outage_ledger", None)
        if battery is None or ledger is None:
            return
        try:
            rows = list(getattr(battery, "_inclement_pending_rows", ()) or ())
            battery._inclement_pending_rows = []  # noqa: SLF001
            if not rows:
                return
            from homeassistant.util import dt as dt_util
            ts = dt_util.now().isoformat()
            for action, description, payload in rows:
                ledger._emit(  # noqa: SLF001
                    action=action, timestamp=ts, description=description,
                    payload=payload, entity_id=None,
                )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("inclement rows tick failed", exc_info=True)

    def _storm_guard_tick(self) -> None:
        """D-B7: Enphase Storm Guard trip-wire. Reads the registry-resolved switch;
        on an IN-SESSION transition to ``on`` from a known non-``on`` value:
        one NM notice + one ``energy.storm_guard_enabled`` anomaly row. The
        first readable value after setup only seeds (``on`` → one WARNING,
        no NM, no row). unavailable/unknown/missing update nothing. Never a
        decision input. Never raises."""
        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 Table A: battery-only page; no battery
            # configured → nothing to report.
            return
        try:
            eid = self._storm_guard_entity()
            if not eid:
                return
            st = self.hass.states.get(eid)
            val = getattr(st, "state", None)
            if val in (None, "unavailable", "unknown"):
                return
            battery = getattr(self, "_battery", None)
            if battery is not None:
                battery._storm_guard_state = val  # noqa: SLF001 — display attr
            prev = getattr(self, "_storm_guard_last", None)
            self._storm_guard_last = val
            if prev is None:
                if val == "on":
                    _LOGGER.warning(
                        "Enphase Storm Guard is ON at startup (%s) — it can "
                        "fight URA's inclement floor/pre-charge (no notice "
                        "sent for a boot reading)", eid,
                    )
                return
            if val != "on" or prev == "on":
                return
            self.hass.async_create_task(self._send_nm_alert(
                title="Enphase Storm Guard is on",
                message=(
                    "Enphase Storm Guard was switched on. It drives the "
                    "battery reserve and grid charging from its own NWS "
                    "logic and will fight URA's inclement floor and "
                    "narrowed pre-charge. Turn it off unless intended."
                ),
                severity="medium",
            ))
            self.hass.async_create_task(self._emit_storm_guard_anomaly(eid))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("storm guard tick failed", exc_info=True)

    def _storm_guard_entity(self) -> str | None:
        """D-B7 target by registry lookup (STORM_GUARD_PLATFORM +
        STORM_GUARD_UNIQUE_ID_SUFFIX, exactly one `switch.*` match). Cached
        once found; unresolved → None (trip-wire inert), never raises."""
        cached = getattr(self, "_storm_guard_eid", None)
        if cached:
            # A-LOW-4: a cached target whose state vanished (renamed /
            # removed) is re-resolved — cheap, and only while it is missing.
            # A failed re-resolve keeps the old target (inert until it
            # returns), never clears it.
            try:
                if self.hass.states.get(cached) is not None:
                    return cached
            except Exception:  # noqa: BLE001
                return cached
        try:
            from .energy_const import (
                STORM_GUARD_PLATFORM,
                STORM_GUARD_UNIQUE_ID_SUFFIX,
            )
            if not STORM_GUARD_PLATFORM:
                return None
            from homeassistant.helpers import entity_registry as er
            reg = er.async_get(self.hass)
            found = [
                e.entity_id for e in list(reg.entities.values())
                if e.entity_id.startswith("switch.")
                and e.platform == STORM_GUARD_PLATFORM
                and str(e.unique_id or "").endswith(STORM_GUARD_UNIQUE_ID_SUFFIX)
            ]
        except Exception:  # noqa: BLE001
            return cached or None
        if len(found) != 1:
            return cached or None
        self._storm_guard_eid = found[0]
        return found[0]

    async def _emit_storm_guard_anomaly(self, eid: str) -> None:
        """One POINT_IN_TIME anomaly row (same shape as
        `_emit_circuit_anomaly_event`). Never raises."""
        try:
            from ..const import DOMAIN  # noqa: PLC0415
            from homeassistant.util import dt as dt_util  # noqa: PLC0415
            from .anomaly_event import (  # noqa: PLC0415
                AnomalyEvent,
                AnomalySeverity,
                AnomalyType,
                build_context_json,
            )
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database is None:
                return
            await database.save_anomaly_event(AnomalyEvent(
                coordinator="energy",
                type="energy.storm_guard_enabled",
                severity=AnomalySeverity.WARNING,
                anomaly_type=AnomalyType.POINT_IN_TIME,
                detected_at=dt_util.utcnow().isoformat(),
                payload=build_context_json(
                    source_signal="storm_guard_tripwire",
                    extra={"entity_id": eid},
                ),
                entity_id=eid,
            ))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("storm guard anomaly failed", exc_info=True)

    def _buffer_need_tripwire_tick(self) -> None:
        """R2 zero-fire trip-wire (EC strategy revision build 2 part A).

        Drains the battery's ``_r2_tripwire_pending`` queue (filled by
        `BatteryStrategy._tally_buffer_need_night` when a winter pre-dawn
        window starts with the buffer-need forecast unavailable while the
        "Smart Battery Fill" switch is ON). Each entry → ONE NM notice
        via `_send_nm_alert` (same channel as the storm-guard / grid-buy
        notices). Deduped by window start, so one notice per night. Never
        raises."""
        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 Table A: battery-only page; no battery
            # configured → nothing to report.
            return
        self._buffer_need_shortfall_notice_tick()
        try:
            battery = getattr(self, "_battery", None)
            if battery is None:
                return
            pending = list(getattr(battery, "_r2_tripwire_pending", ()) or ())
            if not pending:
                return
            battery._r2_tripwire_pending = []  # noqa: SLF001
            notified = self.__dict__.setdefault("_r2_tripwire_notified", set())
            for summary in pending:
                key = summary.get("window_start")
                if key in notified:
                    continue
                if len(notified) > 64:
                    notified.clear()
                notified.add(key)
                self.hass.async_create_task(self._send_nm_alert(
                    title="Overnight grid fill not sized",
                    message=(
                        "The overnight battery fill could not be sized for "
                        f"the window starting {key}: the load forecast was "
                        f"unavailable ({summary.get('last_source')}), so the "
                        "battery filled to the full buffer target. Sized "
                        f"evaluations tonight: "
                        f"{summary.get('sized_evaluations')}."
                    ),
                    severity="low",
                ))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("buffer need trip-wire tick failed", exc_info=True)

    def _buffer_need_shortfall_notice_tick(self) -> None:
        """Build 2 (operator 2026-12-02): R2 shortfall notice. Drains the
        battery's ``_r2_shortfall_pending`` into ONE low NM per window (same
        channel as the zero-fire notice). Called first by
        `_buffer_need_tripwire_tick`. Never raises."""
        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 Table A: battery-only page; no battery
            # configured → nothing to report.
            return
        try:
            battery = getattr(self, "_battery", None)
            pending = list(getattr(battery, "_r2_shortfall_pending", ()) or ())
            if not pending:
                return
            battery._r2_shortfall_pending = []  # noqa: SLF001
            notified = self.__dict__.setdefault("_r2_shortfall_notified", set())
            for summary in pending:
                key = summary.get("window_start")
                if key in notified:
                    continue
                if len(notified) > 64:
                    notified.clear()
                notified.add(key)
                self.hass.async_create_task(self._send_nm_alert(
                    title="Overnight grid fill fell short",
                    message=(
                        f"The sized overnight fill (target "
                        f"{summary.get('sized_need_pct')}%) ran out in the "
                        f"window starting {key}: the battery sat at its "
                        f"reserve while about {summary.get('shortfall_kwh')} "
                        "kWh came from the grid at the mid-peak rate. If "
                        "this repeats (~2 a month), raise Fill Safety "
                        "Margin."
                    ),
                    severity="low",
                ))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("buffer need shortfall tick failed", exc_info=True)

    def _grid_buy_notify_tick(self) -> None:
        """Observability ("just enough"): ONE NM (severity low) per inclement
        grid-buy episode start, keyed (leg, alert ID) from the battery's
        per-tick `_tick_grid_buy` stamp. None per tick / at episode end /
        for floor-only holds. Boot rule (mirrors D-B7): the first decision
        tick after setup only seeds, so a restart mid-episode does not
        re-fire. Never raises."""
        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 Table A: battery-only page; no battery
            # configured → nothing to report.
            return
        try:
            battery = getattr(self, "_battery", None)
            buy = getattr(battery, "_tick_grid_buy", None) if battery else None
            if getattr(self, "_observation_mode", False):
                # D-LOW-1 (#23): observation mode dispatches nothing — no
                # "started grid-charging" notice, and the pre-onset latch
                # engaged THIS tick is rolled back (later ticks must still
                # run the solar test).
                # Stage E E2.2 rule 5: no buy schedule (and so no floor
                # extension / buy_hours attr) survives observation mode.
                _sched = getattr(battery, "_preonset_buy_schedule", None)
                if isinstance(_sched, dict):
                    _sched.clear()
                eid_engaged = getattr(battery, "_tick_preonset_engaged_id", None)
                if eid_engaged:
                    latch = getattr(battery, "_preonset_precharge_latch", {})
                    if latch.get(eid_engaged) == "engaged":
                        del latch[eid_engaged]
                    battery._tick_preonset_engaged_id = None  # noqa: SLF001
                return
            notified = self.__dict__.setdefault("_grid_buy_notified", set())
            key = (buy.get("leg"), buy.get("alert_id")) if buy else None
            if not getattr(self, "_grid_buy_seeded", False):
                self._grid_buy_seeded = True
                if key is not None:
                    notified.add(key)
                    _LOGGER.info(
                        "inclement grid buy already in progress at startup "
                        "(%s) — no notice", key,
                    )
                return
            if key is None or key in notified:
                return
            if len(notified) > 256:
                notified.clear()
            notified.add(key)
            leg_txt = {
                "preonset": "pre-onset (before the hazard starts)",
                "zone": "full hold (zone product)",
                "polygon": "verified-local warning top-up",
            }.get(buy.get("leg"), str(buy.get("leg")))
            fc = (
                " Local forecast confirmed the hazard."
                if buy.get("leg") in ("zone", "preonset")
                and buy.get("forecast_confirmed") else ""
            )
            self.hass.async_create_task(self._send_nm_alert(
                title="Battery grid charging for storm",
                message=(
                    f"URA started grid-charging the battery for "
                    f"{buy.get('event')}: {leg_txt}, target "
                    f"{buy.get('target')}%.{fc}"
                ),
                severity="low",
            ))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("grid buy notify tick failed", exc_info=True)

    def _ledger_anchor_moves(self, old: Any, new: Any) -> bool:
        """EC reserve oracle phase 2 (fix-up HIGH-2, round 2): does a ledger
        stamp ``old -> new`` move `_last_reserve_level_at`? Not when the two
        are the plain/nudge pair of ONE desire — keyed on the POST-overlay
        effective desire (an EVSE hold of 98 alternates 98/99) and on the
        pre-overlay desire. Same contract as a same-value retry: the pending
        watchdog episode is not re-anchored. Used by the timer tap and both
        EVSE overlay stamps."""
        if old == new:
            return False
        battery = getattr(self, "_battery", None)
        if battery is None:
            return True
        from .energy_battery import ledger_anchor_moves  # noqa: PLC0415
        return ledger_anchor_moves(battery, old, new, self._ledger_anchor_keys())

    def _ledger_anchor_keys(self) -> tuple:
        """(pre-overlay strategy desire, post-overlay effective desire)."""
        battery = getattr(self, "_battery", None)
        eff = None
        wv = getattr(self, "_write_verifier", None)
        if wv is not None and battery is not None:
            try:
                eff = wv._effective_reserve_desired(battery)  # noqa: SLF001
            except Exception:  # noqa: BLE001
                eff = None
        return (getattr(battery, "_last_reserve_level_desired", None), eff)

    def _record_reserve_dispatch(
        self,
        *,
        status: WriteStatus,
        path: str,
        target: str,
        value: Any,
        reason: str | None,
        pre_state: float | None = None,
    ) -> None:
        """EC-RESERVE-WRITE-GOVERNOR-1 — ONE `reserve_write` activity row per
        REAL reserve dispatch (INV-G2). Never raises; never awaited.

        Called from exactly three sites: C1 `_tap_write_verifier` reserve
        leg (path="timer"), C2 `_evaluate_battery` (path="evaluate",
        DEFERRED) and C3 `BatteryStrategy.force_redispatch`
        (path="redispatch"). Nothing here feeds back into dispatch
        (INV-G3): every read is pure, the DB write is fire-and-forget
        (`hass.async_create_task`, same contract as
        `hvac_setpoint._schedule_climate_write_row`).

        Row semantics:
          * `status` — imported `hvac_strategy.WriteStatus`, stored as
            `.value` (`applied` / `failed` / `deferred`). A gated no-op
            re-send means `SKIPPED_ALREADY_CORRECT` and is NOT written.
          * `value` — the DISPATCHED value (post-overlay), never the desire.
          * `desire` — pre-overlay `_last_reserve_level_desired`.
          * `hold_owner` — `WriteVerifier._resolve_hold_owner(battery)`
            verbatim: the highest-precedence ACTIVE subsystem, not the
            value's source (G-7). `evse_hold_soc` is carried so
            provenance can be derived (compare desire/value/evse_hold_soc).
          * `inclement_floor` — `max(reserve_soc, dec.reserve_floor)` iff
            the cached inclement decision is `partial_hold`, else None.
            Same expression as the `_floor_reserve` wraps + narration.
          * `floor_ok` — `value >= inclement_floor` (None when no floor).
            OBSERVED, not enforced: the wraps enforce the floor.
          * Change gate (R3-01 / G-5): for APPLIED/DEFERRED rows on a
            non-redispatch path, the row is skipped only when
            `(path, value, hold_owner)` equals the memo AND the pre-write
            hardware state (numeric, rounded) already equals `value`.
            Drift corrections (cloud reverted, URA re-sends) and cloud-lag
            re-sends therefore always log; steady overlay re-sends at a
            value the hardware already holds are gated. FAILED and every
            redispatch row bypass the gate. Every written APPLIED/DEFERRED
            row updates the memo; a FAILED row never does (D-4: a recovered
            re-send must log). RAM-only: first post-boot write always logs.
        """
        try:
            battery = getattr(self, "_battery", None)
            value_i = int(max(0, min(100, int(value))))
            # EC reserve oracle phase 2 (4.5, RG-M1): the attempt / landed
            # stamps are written HERE, at the top, BEFORE the change gate
            # and the no-database return, so every dispatch at all four
            # points stamps them. Attempt: every status. Landed: APPLIED
            # only (a raise or the CM path's unseen DEFERRED never lands).
            # RAM-only (restart = None). Own guard: never poisons the row.
            if battery is not None:
                try:
                    from homeassistant.util import dt as _dtu  # noqa: PLC0415
                    _stamp_now = _dtu.utcnow()
                    battery._reserve_last_attempt_value = value_i
                    battery._reserve_last_attempt_at = _stamp_now
                    battery._reserve_last_attempt_failed = (
                        status is WriteStatus.FAILED
                        or (status is WriteStatus.DEFERRED and path != "evaluate")
                    )
                    if status is WriteStatus.APPLIED:
                        battery._reserve_last_ok_value = value_i
                        battery._reserve_last_ok_at = _stamp_now
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("reserve stamps failed", exc_info=True)
            desire = getattr(battery, "_last_reserve_level_desired", None)
            hold_owner: str | None = None
            verifier = getattr(self, "_write_verifier", None)
            if verifier is not None and battery is not None:
                try:
                    hold_owner = verifier._resolve_hold_owner(battery)  # noqa: SLF001
                except Exception:  # noqa: BLE001
                    hold_owner = None
            inclement_floor: int | None = None
            dec = getattr(battery, "_last_inclement_decision", None)
            if (
                dec is not None
                and getattr(dec, "hold_depth", None) == "partial_hold"
            ):
                inclement_floor = max(
                    int(battery.reserve_soc), int(dec.reserve_floor),
                )
            floor_ok: bool | None = (
                value_i >= inclement_floor if inclement_floor is not None else None
            )
            # EC storm/blind Stage A D-A4 (additive): the REGISTERED tick
            # floor + the cached decision's hold depth, read synchronously
            # here, before the DB task is scheduled. INV-1 live falsifier:
            # `value < tick_floor`. `inclement_floor`/`floor_ok` keep their
            # partial-only semantics (Non-goal 1).
            tick_floor = getattr(battery, "_tick_reserve_floor", None)
            tick_hold_depth = getattr(dec, "hold_depth", None)
            # EC storm Stage B D-B6 (additive): the prepare floor registered
            # this tick + its event (INV-6 falsifier keys on non-null).
            # Only when a floor was registered THIS tick (an early return
            # before registration leaves the cached decision stale).
            tick_preonset_floor = (
                getattr(dec, "preonset_floor", None)
                if tick_floor is not None else None
            )
            preonset_event = (
                getattr(dec, "preonset_event", None)
                if tick_preonset_floor is not None else None
            )
            key = (path, value_i, hold_owner)
            gated = (
                status in (WriteStatus.APPLIED, WriteStatus.DEFERRED)
                and path != "redispatch"
            )
            if (
                gated
                and key == getattr(self, "_last_reserve_row_key", None)
                and pre_state is not None
                and int(round(float(pre_state))) == value_i
            ):
                return  # SKIPPED_ALREADY_CORRECT — not written
            db = None
            try:
                db = self.hass.data.get(_DOMAIN, {}).get("database")
            except Exception:  # noqa: BLE001
                db = None
            if db is None:
                _LOGGER.debug(
                    "reserve_write row skipped (no database) status=%s path=%s "
                    "value=%s", status.value, path, value_i,
                )
                return
            import inspect  # local — cheap, avoids top-level churn
            import json
            from homeassistant.util import dt as dt_util
            payload = {
                "status": status.value,
                "path": path,
                "value": value_i,
                "desire": desire,
                "evse_hold_soc": getattr(self, "_evse_hold_soc", None),
                "hold_owner": hold_owner,
                "inclement_floor": inclement_floor,
                "floor_ok": floor_ok,
                "tick_floor": tick_floor,
                "tick_hold_depth": tick_hold_depth,
                "tick_preonset_floor": tick_preonset_floor,
                "preonset_event": preonset_event,
                "pre_state": pre_state,
                "reason": reason,
                # EC reserve oracle phase 2 D1.3 (additive): which reference
                # the decision-side send/skip used on the last tick.
                "reserve_reference_source": getattr(
                    battery, "_reserve_reference_source", None,
                ),
            }
            from .energy_const import RESERVE_WRITE_LOG_IMPORTANCE
            _coro = db.log_activity(
                timestamp=dt_util.utcnow().isoformat(),
                coordinator="energy",
                action="reserve_write",
                room=None,
                zone=None,
                importance=RESERVE_WRITE_LOG_IMPORTANCE,
                description=(
                    f"reserve_write {status.value} path={path} value={value_i} "
                    f"desire={desire} owner={hold_owner}"
                ),
                details_json=json.dumps(payload, default=str),
                entity_id=target,
            )
            # Duck-check: MagicMock-shaped doubles return non-coroutines.
            if inspect.iscoroutine(_coro):
                self.hass.async_create_task(_coro)
            # Review D D-4: a FAILED row must NOT arm the gate — otherwise the
            # next successful re-send of the same value (hardware already
            # holding it, e.g. the EVSE overlay's per-tick append) would be
            # gated and the ledger's last word would stay "failed". Only
            # APPLIED/DEFERRED rows update the memo.
            # EC reserve oracle phase 2 D5: a timer-path DEFERRED row is a
            # raised (`control_change_pending`) write — treat it like FAILED
            # for the memo (D-4: the recovered re-send must log).
            if status is not WriteStatus.FAILED and not (
                status is WriteStatus.DEFERRED and path == "timer"
            ):
                self._last_reserve_row_key = key
        except Exception:  # noqa: BLE001 — defensive; the row never poisons dispatch
            _LOGGER.debug(
                "reserve_write row failed status=%s path=%s",
                getattr(status, "value", status), path, exc_info=True,
            )

    async def _tap_write_verifier(
        self,
        action_spec: Any,
        decision: dict[str, Any],
        dispatch_result: ServiceDispatchResult | None = None,
        *,
        pre_state: float | None = None,
    ) -> None:
        """v5.15.x D1.3 — post-dispatch tap; schedules a delayed
        oracle-vs-commanded compare. READ-ONLY (W-6).

        Fix-up A/B-HIGH-2: stamp the commanded ledger HERE using the
        ACTUAL dispatched value (captures the EVSE-hold ``max()`` raise
        at energy.py:2663-2678). The prior BatteryStrategy._result()
        stamping used the desired pre-hold value; verification then
        compared cloud vs an intent that URA never actually sent.

        Fix-up A-LOW-2: only tap when the action targets the configured
        battery entity id for that service — filters out unrelated
        switches/numbers/selects that happen to share the service name.
        """
        verifier = getattr(self, "_write_verifier", None)
        if verifier is None:
            return
        try:
            svc = action_spec.get("service")
            data = action_spec.get("data") or {}
            target = action_spec.get("target")
        except AttributeError:
            svc = getattr(action_spec, "service", None)
            data = getattr(action_spec, "data", {}) or {}
            target = getattr(action_spec, "target", None)
        if not svc:
            return
        try:
            from homeassistant.util import dt as dt_util
            _now = dt_util.utcnow()
        except Exception:  # noqa: BLE001
            _now = None
        # Resolve configured entity ids for each surface via the choke
        # point so operator overrides route correctly (mirrors
        # _build_entity_map keys).
        battery = getattr(self, "_battery", None)

        def _cfg(key: str, default: str | None = None) -> str | None:
            if battery is None:
                return None
            try:
                # H1 (2026-07-13): match the dispatched target on the same
                # leg the write was emitted to (cloud under cloud-first).
                return battery._get_entity(  # noqa: SLF001
                    key, default, role="write",
                )
            except Exception:  # noqa: BLE001
                return None

        if svc == "number.set_value":
            from .energy_const import DEFAULT_RESERVE_SOC_ENTITY
            reserve_eid = _cfg("reserve_soc_number", DEFAULT_RESERVE_SOC_ENTITY)
            if target and reserve_eid and target != reserve_eid:
                return
            value = data.get("value")
            # Stamp commanded ledger with the ACTUAL dispatched value
            # (post EVSE-hold max()).
            if battery is not None and value is not None:
                try:
                    _new = int(max(0, min(100, int(value))))
                    if _anchor_moves(
                        self, battery._last_reserve_level, _new,  # noqa: SLF001
                    ):
                        battery._last_reserve_level_at = _now  # noqa: SLF001
                    battery._last_reserve_level = _new  # noqa: SLF001
                except (TypeError, ValueError):
                    pass
            # EC-RESERVE-WRITE-GOVERNOR-1 (C1): one reserve_write row per
            # real timer-path dispatch. Row ONLY when the write-leg reserve
            # entity is configured AND is this action's target (G-6) — the
            # tap's own filter above is left untouched.
            if reserve_eid and target == reserve_eid and value is not None:
                # EC reserve oracle phase 2 D5: a `control_change_pending`
                # raise is DEFERRED (outcome unknown, not a failure); any
                # other raise stays FAILED. Neither stamps the landed stamp.
                if dispatch_result is not None and not dispatch_result.ok:
                    _row_status = (
                        WriteStatus.DEFERRED
                        if dispatch_result.translation_key
                        == "control_change_pending"
                        else WriteStatus.FAILED
                    )
                else:
                    _row_status = WriteStatus.APPLIED
                self._record_reserve_dispatch(
                    status=_row_status,
                    path="timer", target=target, value=value,
                    reason=decision.get("reason") if decision else None,
                    pre_state=pre_state,
                )
            await self._note_battery_dispatch_outcome(
                verifier, "reserve_soc", value, svc, dispatch_result, _now,
            )
            await verifier.schedule("reserve_soc", value, _now)
        elif svc in ("switch.turn_on", "switch.turn_off"):
            from .energy_const import DEFAULT_CHARGE_FROM_GRID_ENTITY
            cfg_eid = _cfg(
                "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
            )
            if target and cfg_eid and target != cfg_eid:
                return
            cmd_bool = (svc == "switch.turn_on")
            self._stamp_cfg_ledger(cmd_bool, _now)
            # EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D3: a backoff-suppressed
            # re-send stamps the intent ledger (same value) but records no
            # dispatch outcome, no churn count and no new verify schedule
            # (the last real send's record stays live).
            if isinstance(action_spec, dict) and action_spec.get(
                "_resend_suppressed",
            ):
                _LOGGER.debug(
                    "write_verifier tap: CFG %s suppressed by backoff "
                    "(ledger stamped, no schedule)", svc,
                )
                return
            # Ledger semantics UNCHANGED (B2): it is an INTENT ledger and
            # stays stamped on a failed write, so D2b keeps EVs breaker-held
            # after a failed `turn_on` (fail-closed).
            _failed = await self._note_battery_dispatch_outcome(
                verifier, "charge_from_grid", cmd_bool, svc,
                dispatch_result, _now,
            )
            if (
                _failed
                and not cmd_bool
                and battery is not None
                and getattr(battery, "_grid_charge_withheld_untrusted", False)
            ):
                # D5: the D3 withhold's own turn_off did not land.
                battery._grid_charge_withhold_dispatch_failed = True  # noqa: SLF001
            await verifier.schedule("charge_from_grid", cmd_bool, _now)
        elif svc == "select.select_option":
            from .energy_const import DEFAULT_STORAGE_MODE_ENTITY
            cfg_eid = _cfg("storage_mode", DEFAULT_STORAGE_MODE_ENTITY)
            if target and cfg_eid and target != cfg_eid:
                return
            option = data.get("option")
            # Fix-up A-HIGH-2 storage_mode gate: only stamp/schedule
            # when the option was actually appended to actions (i.e. a
            # real select action ran).
            if option is None:
                return
            # H1 (2026-07-13): under cloud-first writes, the dispatched
            # option is a cloud LABEL ("Self-Consumption"). Normalize it
            # back to local vocab for the ledger + verify schedule so
            # `_compare` (which maps oracle cloud→local) stays coherent.
            from .energy_const import STORAGE_MODE_CLOUD_TO_LOCAL
            normalized_option = STORAGE_MODE_CLOUD_TO_LOCAL.get(
                str(option), option,
            )
            if battery is not None:
                if battery._last_storage_mode_command != normalized_option:  # noqa: SLF001
                    battery._last_storage_mode_command_at = _now  # noqa: SLF001
                battery._last_storage_mode_command = normalized_option  # noqa: SLF001
            await self._note_battery_dispatch_outcome(
                verifier, "storage_mode", normalized_option, svc,
                dispatch_result, _now,
            )
            await verifier.schedule("storage_mode", normalized_option, _now)

    def _stamp_cfg_ledger(self, cmd_bool: bool, now: Any) -> None:
        """Review A M1 — the ONE CFG command-ledger stamp, used by every
        CFG dispatch path (decision-tick tap + manager evaluate path).
        Ledger `_at` moves only on a value change (write-verify
        supersession contract, unchanged); every turn_on ALSO refreshes
        `_last_cfg_on_dispatch_at`, which `_cfg_ledger_says_on` reads."""
        battery = getattr(self, "_battery", None)
        if battery is not None:
            if battery._last_charge_from_grid_command != cmd_bool:  # noqa: SLF001
                battery._last_charge_from_grid_command_at = now  # noqa: SLF001
            battery._last_charge_from_grid_command = cmd_bool  # noqa: SLF001
        if cmd_bool:
            self._last_cfg_on_dispatch_at = now

    async def _note_battery_dispatch_outcome(
        self,
        verifier: Any,
        surface: str,
        commanded: Any,
        service: str,
        dispatch_result: ServiceDispatchResult | None,
        now: Any,
    ) -> bool:
        """B2: count the write for the churn trip-wire (I-R4) and, when
        the service call raised, record ``dispatch_failed`` + anomaly + NM
        (I-R1). Returns True iff the dispatch failed. ``None`` result
        (legacy stub / nothing dispatched) = not failed."""
        await verifier.note_dispatch(surface, now)
        if dispatch_result is None or dispatch_result.ok:
            # EC reserve oracle phase 2 D5: a dispatch that did not raise
            # closes the surface's `control_change_pending` episode.
            _ok_hook = getattr(verifier, "note_dispatch_succeeded", None)
            if _ok_hook is not None:
                await _ok_hook(surface)
            return False
        await verifier.record_dispatch_failed(
            surface, commanded, service,
            dispatch_result.exc_type, dispatch_result.translation_key,
        )
        return True

    async def _dispatch_generator_alerts(self) -> None:
        """E3: generator alerts. NM alerts cycle 1 D7b: graded ONCE here, at
        the first running tick (where `_alerted_running` latches one alert
        per run), by grid state and the exercise window."""
        gen_alerts = self._generator.check_alerts()
        for alert in gen_alerts:
            _gen_sev = alert.get("severity", "high")
            if alert.get("type") == "generator_running":
                _gen_sev = self._grade_generator_run()
            await self._send_nm_alert(
                title="Generator Running",
                message=alert.get("message", "Generator status change"),
                severity=_gen_sev,
                hazard_type="generator",
                location="generator",
            )

    def _grade_generator_run(self, now: datetime | None = None) -> str:
        """NM alerts cycle 1 D7b: generator run severity (6 cells).

        Grid state from the existing ``WriteVerifier._grid_outage_active``
        (True = outage, False = grid up, None = unknown). Exercise window
        from ``GENERATOR_EXERCISE_WINDOW`` (local weekday + time range;
        the outage ledger's cloud calendar only logs generator events
        inside off-grid episodes, so it cannot mark exercise runs).

        | grid    | inside window | outside |
        | outage  | critical      | critical |
        | up      | low           | high     |
        | unknown | high          | critical |
        """
        outage: bool | None = None
        verifier = getattr(self, "_write_verifier", None)
        battery = getattr(self, "_battery", None)
        if verifier is not None and battery is not None:
            try:
                outage = verifier._grid_outage_active(battery)  # noqa: SLF001
            except Exception:  # noqa: BLE001
                outage = None
        if now is None:
            from homeassistant.util import dt as _dt  # noqa: PLC0415

            now = _dt.now()
        inside = _in_generator_exercise_window(now)
        if outage is True:
            return "critical"
        if outage is False:
            return "low" if inside else "high"
        return "high" if inside else "critical"

    async def _send_nm_alert(
        self,
        title: str,
        message: str,
        severity: str = "high",
        hazard_type: str = "",
        location: str = "",
        *,
        quiet: bool = False,
        summary_only: bool = False,
    ) -> None:
        """Send an alert through the Notification Manager.

        ``quiet`` / ``summary_only`` (EC-ENPHASE-CONNECTIVITY-RESILIENCE-1
        D2) are passed to ``async_notify`` only when True, so every existing
        call is byte-identical.
        """
        from ..const import DOMAIN
        nm = self.hass.data.get(DOMAIN, {}).get("notification_manager")
        if nm is None:
            _LOGGER.warning("Energy NM alert (no NM): %s — %s", title, message)
            return
        try:
            severity_map = {"low": Severity.LOW, "medium": Severity.MEDIUM,
                            "high": Severity.HIGH, "critical": Severity.CRITICAL}
            _extra: dict[str, Any] = {}
            if quiet:
                _extra["quiet"] = True
            if summary_only:
                _extra["summary_only"] = True
            await nm.async_notify(
                coordinator_id="energy",
                severity=severity_map.get(severity, Severity.HIGH),
                title=title,
                message=message,
                hazard_type=hazard_type or None,
                location=location or None,
                **_extra,
            )
        except Exception:
            # v4.5.20: was debug. Soft-escalate — NM alert failure means
            # operator may miss a notification, but core energy logic
            # continues. Warning + exc_info gives observability without
            # alarming on benign NM-not-loaded states.
            _LOGGER.warning(
                "Energy: NM alert failed (non-fatal): %s",
                title,
                exc_info=True,
            )

    async def _emit_circuit_anomaly_event(self, anomaly: dict) -> None:
        """Emit canonical AnomalyEvent for a circuit anomaly (D4 / D11 / D12).

        Called for each new circuit anomaly alongside the existing NM alert
        path. Never raises — exceptions are swallowed so energy processing
        continues unaffected.
        """
        try:
            from ..const import DOMAIN  # noqa: PLC0415
            from homeassistant.util import dt as dt_util  # noqa: PLC0415
            from .anomaly_event import (  # noqa: PLC0415
                AnomalyEvent,
                AnomalySeverity,
                AnomalyType,
                build_context_json,
            )

            # v4.7.12 D2: local renamed `anomaly_subtype` to avoid clashing
            # with the new ``AnomalyType`` import / ``anomaly_type`` kwarg.
            anomaly_subtype = anomaly.get("type", "tripped_breaker")
            circuit_name = anomaly.get("circuit", "unknown")
            entity_id = anomaly.get("entity_id")

            _ctx = build_context_json(
                source_signal="SIGNAL_SAFETY_HAZARD",
                extra={k: v for k, v in anomaly.items() if k != "entity_id"},
            )
            severity = (
                AnomalySeverity.CRITICAL
                if anomaly_subtype == "tripped_breaker"
                else AnomalySeverity.WARNING
            )
            _event = AnomalyEvent(
                coordinator="energy",
                type=f"energy.circuit_{anomaly_subtype}",
                severity=severity,
                anomaly_type=AnomalyType.POINT_IN_TIME,
                detected_at=dt_util.utcnow().isoformat(),
                payload=_ctx,
                entity_id=entity_id,
            )
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database is not None:
                await database.save_anomaly_event(_event)
                _LOGGER.info(
                    "Circuit anomaly event emitted: type=%s circuit=%s",
                    anomaly_subtype, circuit_name,
                )
            # D12: fire activity_logger (awaited — A5 fix: avoid untracked task)
            activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")
            if activity_logger:
                await activity_logger.log(
                    coordinator="energy",
                    action="anomaly",
                    description=(
                        f"Circuit {anomaly_subtype} on {circuit_name} "
                        f"z={anomaly.get('z_score', 0.0):.2f}"
                    ),
                    importance="critical" if anomaly_subtype == "tripped_breaker" else "notable",
                    entity_id=entity_id,
                    details={
                        "type": f"energy.circuit_{anomaly_subtype}",
                        "circuit": circuit_name,
                        "z_score": anomaly.get("z_score", 0.0),
                    },
                )
        except Exception:
            _LOGGER.debug("_emit_circuit_anomaly_event failed (swallowed)", exc_info=True)

    # =========================================================================
    # v3.13.1: DATA PIPELINE HELPERS
    # =========================================================================

    def _get_house_avg_climate(self) -> tuple[float | None, float | None]:
        """Return (house_avg_temp, house_avg_humidity) from room coordinators.

        Iterates room config entries and reads their temperature/humidity
        sensor states to compute whole-house averages.
        """
        from ..const import (
            DOMAIN, CONF_ENTRY_TYPE, ENTRY_TYPE_ROOM,
            CONF_TEMPERATURE_SENSOR, CONF_HUMIDITY_SENSOR,
        )
        temps: list[float] = []
        humids: list[float] = []
        try:
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                config = {**entry.data, **entry.options}
                if config.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_ROOM:
                    continue
                # Temperature
                temp_entity = config.get(CONF_TEMPERATURE_SENSOR)
                if temp_entity:
                    state = self.hass.states.get(temp_entity)
                    if state and state.state not in ("unknown", "unavailable"):
                        try:
                            temps.append(float(state.state))
                        except (ValueError, TypeError):
                            pass
                # Humidity
                hum_entity = config.get(CONF_HUMIDITY_SENSOR)
                if hum_entity:
                    state = self.hass.states.get(hum_entity)
                    if state and state.state not in ("unknown", "unavailable"):
                        try:
                            humids.append(float(state.state))
                        except (ValueError, TypeError):
                            pass
        except Exception:
            # v4.5.20: was bare `pass`. Energy decision cycle calls this
            # every ~15 min; silent failure means house-climate context
            # missing from history snapshots with zero log signal.
            # Caller accepts (None, None) gracefully, so we still pass
            # but log first.
            _LOGGER.warning(
                "Energy: _get_house_avg_climate iteration failed — "
                "history snapshots will use None for climate",
                exc_info=True,
            )

        avg_temp = sum(temps) / len(temps) if temps else None
        avg_humidity = sum(humids) / len(humids) if humids else None
        return avg_temp, avg_humidity

    def _update_power_profiles(self) -> None:
        """Update room power profiles from room coordinator data."""
        from ..const import DOMAIN, STATE_POWER_CURRENT, STATE_OCCUPIED
        from ..coordinator import UniversalRoomCoordinator
        from homeassistant.util import dt as dt_util

        now = dt_util.now()
        time_bin = get_time_bin(now.hour)
        day_type = 1 if now.weekday() >= 5 else 0

        try:
            for key, value in self.hass.data.get(DOMAIN, {}).items():
                if not isinstance(value, UniversalRoomCoordinator):
                    continue
                coord_data = value.data
                if not coord_data:
                    continue

                room_id = value.entry.data.get("room_name", "unknown")
                power = coord_data.get(STATE_POWER_CURRENT, 0)
                is_occupied = coord_data.get(STATE_OCCUPIED, False)

                if power is not None and power >= 0:
                    self._power_profiles.update(
                        room_id, time_bin, day_type, float(power), is_occupied
                    )
        except Exception:
            # v4.5.20: was debug. Iterates hass.data registry — mutation
            # during iteration or coord-data shape changes can silently
            # halt B4 L2 power profile learning indefinitely. Escalate.
            _LOGGER.warning(
                "Power profile update error — B4 L2 learning skipped this cycle",
                exc_info=True,
            )

    def _collect_room_ids(self) -> list[str]:
        """Collect room names from room config entries.

        Uses raw room_name (e.g. "Living Room") to match Bayesian predictor
        format — the predictor stores room names as-is from room_transitions.
        """
        from ..const import DOMAIN, CONF_ENTRY_TYPE, ENTRY_TYPE_ROOM
        room_ids = []
        try:
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                config = {**entry.data, **entry.options}
                if config.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ROOM:
                    room_ids.append(config.get("room_name", entry.title))
        except Exception:
            pass
        return room_ids

    def _get_rooms_energy_total(self) -> float | None:
        """Return sum of energy_today from all room coordinators."""
        from ..const import DOMAIN
        from ..coordinator import UniversalRoomCoordinator
        try:
            rooms_total = 0.0
            for data in self.hass.data.get(DOMAIN, {}).values():
                if isinstance(data, UniversalRoomCoordinator):
                    if hasattr(data, 'data') and isinstance(data.data, dict):
                        energy = data.data.get("energy_today")
                        if energy is not None:
                            rooms_total += energy
            return round(rooms_total, 2) if rooms_total > 0 else None
        except Exception:
            return None

    def _get_occupied_room_count(self) -> int:
        """Return count of occupied rooms from presence coordinator."""
        from ..const import DOMAIN
        try:
            manager = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            if manager is None:
                return 0
            presence = manager.coordinators.get("presence")
            if presence is None:
                return 0
            count = 0
            for tracker in presence.zone_trackers.values():
                rooms = tracker.to_dict().get("rooms", {})
                for occ in rooms.values():
                    if occ:
                        count += 1
            return count
        except Exception:
            return 0

    def _get_occupancy_counts(self) -> tuple[int, int]:
        """Return (occupied_room_count, occupied_zone_count) from presence coordinator."""
        from ..const import DOMAIN
        try:
            manager = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            if manager is None:
                return 0, 0
            presence = manager.coordinators.get("presence")
            if presence is None:
                return 0, 0
            room_count = 0
            zone_count = 0
            for tracker in presence.zone_trackers.values():
                zone_occupied = False
                rooms = tracker.to_dict().get("rooms", {})
                for occ in rooms.values():
                    if occ:
                        room_count += 1
                        zone_occupied = True
                if zone_occupied:
                    zone_count += 1
            return room_count, zone_count
        except Exception:
            return 0, 0

    async def _periodic_db_writes(self, decision: dict) -> None:
        """Run periodic DB writes sequentially to avoid SQLite contention."""
        await self._log_energy_history_snapshot(decision)
        await self._log_external_conditions_snapshot()
        await self._save_evse_state()
        await self._save_circuit_state()
        # v3.13.2: Save baselines every 3rd cycle alongside other DB writes
        await self._save_energy_baselines()
        # v3.15.0: Envoy cache + midnight snapshot (serialized with other writes)
        await self._save_envoy_cache()
        await self._save_midnight_snapshot()
        # A/B-HIGH-3 fix-up: persist the load-shedding bundle each cycle so
        # a watchdog kill (no async_teardown — the dominant restart mode,
        # cf. v5.2.2 / 2026-06-09 incident) can still rebuild shed state on
        # startup. Throttled to write-on-change in `_save_load_shedding_level`
        # so steady-state cost is one no-op check, not a DB hit.
        await self._save_load_shedding_level()

    async def _save_circuit_state(self) -> None:
        """Persist SPAN circuit monitor state to DB for restart recovery."""
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        if not self._circuits._circuits:
            return
        try:
            circuits_dict = {}
            for entity_id, circuit in self._circuits._circuits.items():
                circuits_dict[entity_id] = {
                    "was_loaded": circuit.was_loaded,
                    "zero_since": circuit.zero_since,
                    "alerted": circuit.alerted,
                }
            await db.save_circuit_state(circuits_dict)
        except Exception as e:
            _LOGGER.warning("Could not save circuit state to DB: %s", e)

    async def _restore_circuit_state(self) -> None:
        """Restore SPAN circuit monitor state from DB after restart."""
        import time
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            saved = await db.restore_circuit_state()
            if not saved:
                return
            # Ensure circuits are discovered first
            if not self._circuits._discovered:
                self._circuits.discover_circuits()
            now = time.time()
            restored_count = 0
            for entity_id, state in saved.items():
                if entity_id in self._circuits._circuits:
                    circuit = self._circuits._circuits[entity_id]
                    circuit.was_loaded = state.get("was_loaded", False)
                    # H1 fix: Reset stale zero_since to now to avoid
                    # false tripped-breaker alerts from pre-restart timestamps
                    raw_zs = state.get("zero_since")
                    if raw_zs is not None:
                        circuit.zero_since = now
                    else:
                        circuit.zero_since = None
                    circuit.alerted = state.get("alerted", False)
                    restored_count += 1
            if restored_count:
                _LOGGER.info("Restored circuit state for %d circuits", restored_count)
        except Exception as e:
            _LOGGER.warning("Could not restore circuit state: %s", e)

    async def _save_energy_baselines(self) -> None:
        """Persist MetricBaselines (circuit power + peak import) to metric_baselines table."""
        import aiosqlite
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            # Collect all baselines: circuit power + peak import
            all_baselines = list(self._circuits.get_baselines_for_save().values())
            all_baselines.append(self._peak_import_baseline)
            all_baselines.append(self._soc_at_peak_baseline)
            all_baselines.append(self._daily_import_cost_baseline)
            all_baselines.append(self._solar_forecast_error_baseline)
            async with aiosqlite.connect(db.db_file, timeout=30.0) as conn:
                await conn.execute("PRAGMA busy_timeout=30000")
                for baseline in all_baselines:
                    if baseline.sample_count == 0:
                        continue
                    await conn.execute("""
                        INSERT OR REPLACE INTO metric_baselines
                        (coordinator_id, metric_name, scope,
                         mean, variance, sample_count, last_updated)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (
                        baseline.coordinator_id,
                        baseline.metric_name,
                        baseline.scope,
                        baseline.mean,
                        baseline.variance,
                        baseline.sample_count,
                        baseline.last_updated,
                    ))
                saved_count = sum(1 for b in all_baselines if b.sample_count > 0)
                await conn.commit()
                _LOGGER.debug("Saved %d energy baselines", saved_count)
        except Exception as e:
            _LOGGER.warning("Could not save energy baselines: %s", e)

    async def _restore_energy_baselines(self) -> None:
        """Restore MetricBaselines from metric_baselines table.

        v5.12.0 SPAN circuit-identity re-key + RESUMABLE migration
        (v5.13.1 hotfix — was one-shot in v5.13.0):
        pre-migration rows carry scope=friendly_name. We back up each
        migrated row to `metric_baselines_pruned_backup` (v4.7.32 pattern)
        BEFORE rewriting scope to the rename-stable entity-registry
        unique_id, then INSERT a `_migration/circuit_scope_v2` sentinel
        (informational — records that the migration path executed at
        least once; does NOT gate subsequent boots).

        Boot-ordering resilience (v5.13.1): if the span_panel integration
        has not populated hass.states by the time
        `_restore_energy_baselines` runs, `discover_circuits()` returns
        no matches on boot N and rows fall through to
        `mig_unmatched_left`. On boot N+1 (once span_panel is up),
        the friendly→unique and entity_id→unique rewrite branches
        must run AGAIN so those rows finally migrate. The rewrite
        branches are per-row idempotent (branch 1 handles already-v2
        rows without rewriting) so re-running them is safe.

        Sentinel purpose: log verbosity only. First boot: INFO summary
        of what happened. Later boots: INFO when work happened this
        boot (progress made), DEBUG when nothing changed.

        Reversibility (extends v4.7.32):
            INSERT OR IGNORE INTO metric_baselines
              (coordinator_id, metric_name, scope, mean, variance,
               sample_count, last_updated)
            SELECT coordinator_id, metric_name, scope, mean, variance,
                   sample_count, last_updated
            FROM metric_baselines_pruned_backup
            WHERE coordinator_id='energy' AND metric_name='circuit_power';
            -- F12 rollback caveat: also delete the migration sentinel so
            -- the next boot's summary log reports the first-boot INFO line
            -- again (the sentinel is informational-only post-v5.13.1; the
            -- rewrite branches always run when rows resolve, gated per-row
            -- by the already-v2 short-circuit — not by the sentinel):
            DELETE FROM metric_baselines
              WHERE coordinator_id='energy'
                AND metric_name='_migration'
                AND scope='circuit_scope_v2';
            -- Any unique_id-keyed rows that were WRITTEN after migration
            -- (from live samples during the current release window) are
            -- harmless leftovers post-rollback: they simply won't have a
            -- friendly-scoped predecessor and the runtime chain in
            -- `_get_power_baseline` will keep using them. They can be
            -- DELETED manually if strict pre-migration parity is required.
        """
        import aiosqlite
        from .coordinator_diagnostics import MetricBaseline
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        # Ensure circuits are discovered so we can match baselines to entity_ids
        if not self._circuits._discovered:
            self._circuits.discover_circuits()
        try:
            async with aiosqlite.connect(db.db_file, timeout=30.0) as conn:
                await conn.execute("PRAGMA busy_timeout=30000")
                conn.row_factory = aiosqlite.Row

                # Ensure the reversible-backup table exists BEFORE the migration
                # path may need to write to it. Same shape as v4.7.32.
                await conn.execute(
                    "CREATE TABLE IF NOT EXISTS metric_baselines_pruned_backup ("
                    "coordinator_id TEXT, metric_name TEXT, scope TEXT, "
                    "mean REAL, variance REAL, sample_count INTEGER, "
                    "last_updated TEXT, pruned_at TEXT)"
                )

                # v5.12.0 F1: wrap the ENTIRE scan/backup/rewrite/DELETE/sentinel
                # + orphan-prune sequence in a single BEGIN IMMEDIATE transaction.
                # A crash mid-loop must leave the DB fully pre-migration (sentinel
                # unwritten → clean re-run on next boot). We keep the connection
                # open across the transaction so the aiosqlite driver's implicit
                # autocommit doesn't defeat atomicity.
                await conn.execute("BEGIN IMMEDIATE")
                # `circuit_baselines` and other counters are declared here so the
                # post-commit `restore_baselines` step (in-memory state must
                # lead disk state) can consume them.
                circuit_baselines: dict[str, MetricBaseline] = {}
                unmatched = 0
                stale_unmapped: list[str] = []
                mig_rewritten = 0
                mig_rewritten_from_entity_id = 0  # F2: separate counter
                mig_already_v2 = 0
                mig_unmatched_left: list[str] = []
                mig_attached_via_entity_id = 0  # F2: no rewrite, just attach
                try:
                    # v5.12.0 / v5.13.1: sentinel row indicates the
                    # friendly_name→unique_id migration path has executed at
                    # least once. It is INFORMATIONAL — it drives log
                    # verbosity only. The rewrite branches ALWAYS run when
                    # rows now resolve (per-row idempotent: branch 1
                    # short-circuits rows already keyed on unique_id
                    # without rewriting). This makes the migration resumable
                    # across the span_panel boot-ordering race (v5.13.1
                    # hotfix — v5.13.0 gated the rewrites on the sentinel,
                    # which permanently blocked re-migration if boot 1
                    # ran before span_panel populated hass.states).
                    # Private `_migration` metric_name is a reserved prefix
                    # (grep confirms no collisions).
                    cursor = await conn.execute(
                        "SELECT 1 FROM metric_baselines "
                        "WHERE coordinator_id='energy' "
                        "AND metric_name='_migration' AND scope='circuit_scope_v2'"
                    )
                    sentinel_row = await cursor.fetchone()
                    sentinel_present = sentinel_row is not None

                    # Build lookup maps for the already-migrated (unique_id)
                    # shape, the pre-migration (friendly_name) shape, and the
                    # entity_id fallback shape (F2 — some rows were written under
                    # scope=entity_id when unique_id was unresolved at save-time
                    # or when the operator saved under a rename-mode circuit).
                    # `circuit` dict keys are entity_ids at runtime.
                    uid_to_entity: dict[str, str] = {}
                    friendly_to_entity: dict[str, str] = {}
                    entity_id_set: set[str] = set()
                    # F5: detect duplicate friendly_names → WARN with both
                    # candidates, then preserve first-wins semantics.
                    friendly_first: dict[str, str] = {}
                    for eid, circuit in self._circuits._circuits.items():
                        if circuit.unique_id:
                            uid_to_entity[circuit.unique_id] = eid
                        if circuit.friendly_name:
                            fname = circuit.friendly_name
                            if fname in friendly_first:
                                _LOGGER.warning(
                                    "Duplicate SPAN friendly_name '%s' shared by "
                                    "circuits %s and %s — first-wins for baseline "
                                    "restore may attach to the wrong circuit; "
                                    "rename one in the SPAN app to disambiguate",
                                    fname, friendly_first[fname], eid,
                                )
                            else:
                                friendly_first[fname] = eid
                                friendly_to_entity[fname] = eid
                        entity_id_set.add(eid)

                    cursor = await conn.execute("""
                        SELECT metric_name, scope, mean, variance,
                               sample_count, last_updated
                        FROM metric_baselines
                        WHERE coordinator_id = 'energy'
                    """)
                    rows = await cursor.fetchall()
                    from datetime import datetime as _dt, timezone as _tz
                    _migrated_at = _dt.now(_tz.utc).isoformat()
                    for row in rows:
                        # Skip the sentinel itself.
                        if row["metric_name"] == "_migration":
                            continue
                        baseline = MetricBaseline(
                            metric_name=row["metric_name"],
                            coordinator_id="energy",
                            scope=row["scope"],
                            mean=row["mean"],
                            variance=row["variance"],
                            sample_count=row["sample_count"],
                            last_updated=row["last_updated"],
                        )
                        if row["metric_name"] == "peak_import_kw":
                            baseline.max_samples = 1500
                            self._peak_import_baseline = baseline
                        elif row["metric_name"] == "soc_at_peak_start":
                            baseline.max_samples = 365
                            self._soc_at_peak_baseline = baseline
                        elif row["metric_name"] == "daily_import_cost":
                            baseline.max_samples = 365
                            self._daily_import_cost_baseline = baseline
                        elif row["metric_name"] == "solar_forecast_error_pct":
                            baseline.max_samples = 365
                            self._solar_forecast_error_baseline = baseline
                        elif row["metric_name"] == "circuit_power":
                            scope = row["scope"]
                            # 1. Already-v2 shape: scope matches a live unique_id.
                            if scope in uid_to_entity:
                                eid = uid_to_entity[scope]
                                # Rewrite in-memory scope so subsequent
                                # save-loops persist under unique_id even if the
                                # circuit's baseline gets re-fetched. Baseline
                                # was constructed with scope=row["scope"] which
                                # already IS the unique_id here — no-op reassign.
                                baseline.scope = scope
                                circuit_baselines[eid] = baseline
                                mig_already_v2 += 1
                            # 2. Pre-migration shape: scope matches a friendly_name
                            #    that has a resolvable unique_id → rewrite the row.
                            #    v5.13.1: no sentinel gate — this branch runs on
                            #    EVERY boot so rows that were unresolvable on a
                            #    prior boot (span_panel not yet up) get migrated
                            #    once the registry resolves.
                            elif (
                                scope in friendly_to_entity
                                and self._circuits._circuits[
                                    friendly_to_entity[scope]
                                ].unique_id
                            ):
                                eid = friendly_to_entity[scope]
                                new_uid = self._circuits._circuits[eid].unique_id
                                # Back up pre-migration row FIRST (safety).
                                await conn.execute(
                                    "INSERT INTO metric_baselines_pruned_backup "
                                    "SELECT coordinator_id, metric_name, scope, mean, "
                                    "variance, sample_count, last_updated, ? "
                                    "FROM metric_baselines "
                                    "WHERE coordinator_id='energy' "
                                    "AND metric_name='circuit_power' AND scope = ?",
                                    (_migrated_at, scope),
                                )
                                # Rewrite: INSERT OR REPLACE at new scope, DELETE old.
                                await conn.execute(
                                    "INSERT OR REPLACE INTO metric_baselines "
                                    "(coordinator_id, metric_name, scope, mean, "
                                    " variance, sample_count, last_updated) "
                                    "VALUES ('energy', 'circuit_power', ?, ?, ?, ?, ?)",
                                    (
                                        new_uid,
                                        row["mean"],
                                        row["variance"],
                                        row["sample_count"],
                                        row["last_updated"],
                                    ),
                                )
                                await conn.execute(
                                    "DELETE FROM metric_baselines "
                                    "WHERE coordinator_id='energy' "
                                    "AND metric_name='circuit_power' AND scope = ?",
                                    (scope,),
                                )
                                baseline.scope = new_uid
                                circuit_baselines[eid] = baseline
                                mig_rewritten += 1
                            # 2b. F2 (Review B-HIGH-1): scope matches a live
                            #     entity_id. Rows written under scope=entity_id
                            #     (unique_id unresolved at save-time, or saved
                            #     while operator was mid-rename) would otherwise
                            #     be orphaned. Attach directly; if a unique_id
                            #     now resolves AND the migration is running,
                            #     upgrade the row via the same backup→rewrite→
                            #     delete path used by branch 2.
                            elif scope in entity_id_set:
                                eid = scope
                                circuit = self._circuits._circuits[eid]
                                # v5.13.1: no sentinel gate — upgrade whenever
                                # a unique_id now resolves for an entity_id-
                                # scoped row (was gated on `not migration_done`
                                # in v5.13.0, which stranded rows if the boot-1
                                # discovery race hit).
                                if circuit.unique_id:
                                    new_uid = circuit.unique_id
                                    await conn.execute(
                                        "INSERT INTO metric_baselines_pruned_backup "
                                        "SELECT coordinator_id, metric_name, scope, mean, "
                                        "variance, sample_count, last_updated, ? "
                                        "FROM metric_baselines "
                                        "WHERE coordinator_id='energy' "
                                        "AND metric_name='circuit_power' AND scope = ?",
                                        (_migrated_at, scope),
                                    )
                                    await conn.execute(
                                        "INSERT OR REPLACE INTO metric_baselines "
                                        "(coordinator_id, metric_name, scope, mean, "
                                        " variance, sample_count, last_updated) "
                                        "VALUES ('energy', 'circuit_power', ?, ?, ?, ?, ?)",
                                        (
                                            new_uid,
                                            row["mean"],
                                            row["variance"],
                                            row["sample_count"],
                                            row["last_updated"],
                                        ),
                                    )
                                    await conn.execute(
                                        "DELETE FROM metric_baselines "
                                        "WHERE coordinator_id='energy' "
                                        "AND metric_name='circuit_power' AND scope = ?",
                                        (scope,),
                                    )
                                    baseline.scope = new_uid
                                    circuit_baselines[eid] = baseline
                                    mig_rewritten_from_entity_id += 1
                                else:
                                    # No unique_id available (or migration
                                    # already done) — attach in place; on save
                                    # the runtime `_get_power_baseline` chain
                                    # will re-persist under entity_id.
                                    circuit_baselines[eid] = baseline
                                    mig_attached_via_entity_id += 1
                            # 3. "Unmapped Tab" stale scopes → v4.7.32 auto-prune.
                            elif "Unmapped Tab" in str(row["scope"]):
                                stale_unmapped.append(scope)
                            # 4. Unknown scope, no resolution → leave in place at
                            #    INFO. Covers the 3 known orphans (`'Battery Power'`,
                            #    `'Span Left Subpanel Power'`, `'Span Left Unknown
                            #    Power'`) per plan D3.4. Manual DELETE remains the
                            #    exit ramp; we no longer WARN each boot.
                            else:
                                mig_unmatched_left.append(scope)
                                # v5.13.1 review MEDIUM-1: INFO on first boot
                                # only; DEBUG once the sentinel exists so the
                                # 3 known permanent orphans don't emit 3 INFO
                                # lines every boot forever.
                                _unmatched_log = (
                                    _LOGGER.debug if sentinel_present
                                    else _LOGGER.info
                                )
                                _unmatched_log(
                                    "Circuit baseline '%s' has no matching circuit "
                                    "(kept in place; manual DELETE if intentionally orphaned)",
                                    scope,
                                )
                    # F1 note: `restore_baselines` (in-memory) is deferred until
                    # AFTER commit — disk state leads memory state so a crash
                    # doesn't leave RAM promising rows the DB doesn't have.

                    # Insert / refresh the migration sentinel. Informational
                    # only — never gates the rewrite branches. v5.13.1 review
                    # LOW-1: written when absent OR when rewrite work happened
                    # this boot (keeps last_updated = most-recent productive
                    # pass), skipped on steady-state boots (write-volume
                    # discipline: zero needless writes per boot).
                    # (computed inline — the aggregate `_rewrote_this_boot`
                    # is only assembled after the transaction block)
                    _sentinel_work = bool(
                        mig_rewritten
                        or mig_rewritten_from_entity_id
                        or stale_unmapped
                    )
                    if not sentinel_present or _sentinel_work:
                        await conn.execute(
                            "INSERT OR REPLACE INTO metric_baselines "
                            "(coordinator_id, metric_name, scope, mean, variance, "
                            " sample_count, last_updated) "
                            "VALUES ('energy', '_migration', 'circuit_scope_v2', "
                            " 0, 0, 1, ?)",
                            (_migrated_at,),
                        )

                    # F1: Unmapped-Tab prune folded into the same transaction so
                    # crash-mid-prune leaves the DB pre-migration.
                    if stale_unmapped:
                        # Reversible prune: copy each row to a backup table BEFORE
                        # deleting, so a bad prune can be undone with
                        # (use OR IGNORE so a scope that has since relearned is
                        # NOT clobbered — Review B1):
                        #   INSERT OR IGNORE INTO metric_baselines
                        #     (coordinator_id,metric_name,scope,mean,variance,
                        #      sample_count,last_updated)
                        #   SELECT coordinator_id,metric_name,scope,mean,variance,
                        #      sample_count,last_updated
                        #   FROM metric_baselines_pruned_backup;
                        _pruned_at = _migrated_at
                        for _sc in stale_unmapped:
                            await conn.execute(
                                "INSERT INTO metric_baselines_pruned_backup "
                                "SELECT coordinator_id, metric_name, scope, mean, "
                                "variance, sample_count, last_updated, ? "
                                "FROM metric_baselines WHERE coordinator_id='energy' "
                                "AND metric_name='circuit_power' AND scope = ?",
                                (_pruned_at, _sc),
                            )
                            await conn.execute(
                                "DELETE FROM metric_baselines "
                                "WHERE coordinator_id='energy' "
                                "AND metric_name='circuit_power' AND scope = ?",
                                (_sc,),
                            )

                    # F1: single commit — everything above is one atomic write.
                    await conn.commit()
                except Exception:
                    # F1: crash mid-loop must leave the DB fully pre-migration.
                    # WARN — not debug-swallow — so operator sees a broken
                    # migration attempt. Re-raise so the outer except also logs.
                    try:
                        await conn.rollback()
                    except Exception as _rb_err:  # noqa: BLE001
                        _LOGGER.warning(
                            "SPAN scope migration: rollback also failed: %s",
                            _rb_err,
                        )
                    _LOGGER.warning(
                        "SPAN scope migration aborted mid-transaction; "
                        "rolled back to pre-migration state (next boot will retry)"
                    )
                    raise

                # F1: disk state is now durable — safe to update in-memory state.
                if circuit_baselines:
                    self._circuits.restore_baselines(circuit_baselines)

                # F9 / v5.13.1: summary log verbosity.
                #   First boot (sentinel wasn't present): always emit — INFO
                #     if any work happened, DEBUG with '(first boot; nothing
                #     to migrate)' suffix otherwise.
                #   Later boots (sentinel present): INFO when progress was
                #     made this boot (rewrite branches did work), DEBUG when
                #     nothing changed. This makes a boot-N+1 completion of
                #     the migration (after a boot-1 discovery race) visible
                #     without flooding steady-state boots.
                _rewrote_this_boot = (
                    mig_rewritten
                    or mig_rewritten_from_entity_id
                    or stale_unmapped
                )
                _did_work = (
                    _rewrote_this_boot
                    or mig_already_v2
                    or mig_attached_via_entity_id
                    or mig_unmatched_left
                )
                summary_msg = (
                    "SPAN scope migration: %d migrated, "
                    "%d rewritten-from-entity_id, %d attached-via-entity_id, "
                    "%d already-v2, %d unmatched-left-in-place (%s), "
                    "%d unmapped-pruned"
                )
                summary_args = (
                    mig_rewritten,
                    mig_rewritten_from_entity_id,
                    mig_attached_via_entity_id,
                    mig_already_v2,
                    len(mig_unmatched_left),
                    ", ".join(repr(s) for s in mig_unmatched_left) or "-",
                    len(stale_unmapped),
                )
                if not sentinel_present:
                    # First boot on this DB.
                    if _did_work:
                        _LOGGER.info(summary_msg, *summary_args)
                    else:
                        _LOGGER.debug(
                            summary_msg + " (first boot; nothing to migrate)",
                            *summary_args,
                        )
                else:
                    # Subsequent boot — only INFO when progress was made.
                    if _rewrote_this_boot:
                        _LOGGER.info(summary_msg, *summary_args)
                    else:
                        _LOGGER.debug(summary_msg, *summary_args)
                if stale_unmapped:
                    _LOGGER.info(
                        "SPAN: pruned %d orphaned 'Unmapped Tab' circuit baselines "
                        "(backed up to metric_baselines_pruned_backup; reversible). "
                        "Affected scopes will relearn under current names.",
                        len(stale_unmapped),
                    )
                # v5.12.0: `unmatched` is retained for shape parity but is
                # always 0 — orphan rows are now classified into
                # `mig_unmatched_left` (INFO, kept in place) instead of
                # WARNed each boot. F6: restored-count derived from a fresh
                # SELECT that excludes the sentinel — accounting matches
                # the number of real baselines actually in the table.
                cursor = await conn.execute(
                    "SELECT COUNT(*) FROM metric_baselines "
                    "WHERE coordinator_id='energy' AND metric_name != '_migration'"
                )
                _row = await cursor.fetchone()
                _restored_ct = int(_row[0]) if _row else 0
                _LOGGER.info(
                    "Restored %d energy baselines (peak_import: %d samples)",
                    _restored_ct - len(mig_unmatched_left),
                    self._peak_import_baseline.sample_count,
                )
        except Exception as e:
            _LOGGER.debug("Could not restore energy baselines (may not exist yet): %s", e)

    def _register_stop_save_job(self) -> None:
        """Register the Stage-1 shutdown job that persists EC state.

        EC-SHUTDOWN-SAVE-AFTER-WRITER-CLOSED-1: HA does not call
        ``async_teardown`` on a stop/restart (config entries are not
        unloaded), and Stage 2 cancels URA's DB write worker, after which
        every write fast-fails (database.py ``DBShuttingDown``). So state
        changed since the last 15-min periodic save was lost each restart.
        ``async_add_shutdown_job`` runs in Stage 1 while the worker is alive
        (same pattern as the manager.py anomaly-baseline flush).
        """
        self._stop_persist_done = False
        self._ec_stopping = False
        if self._stop_save_unsub is not None:
            return
        try:
            # Zero-arg coroutine: core runs async_run_hass_job(job.job, *()).
            self._stop_save_unsub = self.hass.async_add_shutdown_job(
                HassJob(self._async_persist_on_stop, "ura.energy_stop_save")
            )
        except Exception:  # noqa: BLE001 — defensive
            _LOGGER.debug("EC stop-save job registration failed", exc_info=True)

    async def _async_persist_state(self) -> None:
        """The stop-time persist sequence (shared by Stage-1 job + teardown).

        EVSE state FIRST: the pause-owner sets are safety-relevant (a fresh
        pause must not boot as an ownerless physically-off EVSE), so they
        land even if the timeout cuts the rest of the sequence short.
        """
        await self._save_evse_state()
        # Save peak import history so it survives restarts
        if self._peak_import_history:
            await self._save_peak_import_history()
        await self._save_power_profiles()
        # v3.13.1: Save circuit monitor state
        await self._save_circuit_state()
        # v3.13.2: Save energy baselines
        await self._save_energy_baselines()
        # v3.15.0: Save envoy cache, midnight snapshot, load shedding level
        await self._save_envoy_cache()
        await self._save_midnight_snapshot()
        await self._save_load_shedding_level()
        # EC-COST-AND-FORECAST-MATH-1 D1: unload save of the B2 inventory.
        await self._save_arbitrage_inventory()

    async def _async_persist_on_stop(self) -> None:
        """Stage-1 shutdown job: stop the decision timer, then persist.

        Bounded by ``EC_STOP_SAVE_TIMEOUT_S`` so a wedged DB cannot eat the
        shared 20 s Stage-1 budget. Idempotent: the latch is set before the
        first await, so a second call (or a later teardown) does not re-save.
        """
        if self._stop_persist_done:
            return
        self._stop_persist_done = True
        # No EC actuation after Stage 1: stop every timer/listener first.
        self._ec_stopping = True
        self._cancel_actuation_timers()
        # Let an in-flight decision cycle finish (bounded) so the persist
        # captures its result instead of racing it.
        try:
            async with asyncio.timeout(EC_STOP_CYCLE_WAIT_S):
                while getattr(self, "_cycle_in_flight", False):
                    await asyncio.sleep(0.05)
        except TimeoutError:
            _LOGGER.debug("EC stop: decision cycle still in flight; persisting")
        try:
            await self._disarm_dtg_bounded()
        except Exception:  # noqa: BLE001 — never break HA shutdown
            _LOGGER.warning("DTG disarm at stop failed", exc_info=True)
        try:
            async with asyncio.timeout(EC_STOP_SAVE_TIMEOUT_S):
                await self._async_persist_state()
        except TimeoutError:
            _LOGGER.warning(
                "Energy STOP save exceeded %ds — abandoning flush to avoid "
                "stalling HA shutdown",
                EC_STOP_SAVE_TIMEOUT_S,
            )
        except Exception:  # noqa: BLE001 — never break HA shutdown
            _LOGGER.warning("Energy STOP save failed", exc_info=True)

    def _cancel_actuation_timers(self) -> None:
        """Cancel every EC timer/listener that can actuate or write.

        Shared by async_teardown and the Stage-1 stop job
        (EC-SHUTDOWN-SAVE-AFTER-WRITER-CLOSED-1). Idempotent.
        """
        # EC-BILL B-L3 fix-up: stop new utility-statistics refreshes before
        # any await below lets an in-flight decision cycle finish.
        self._utility_stats_closed = True
        # Cancel timer FIRST to prevent concurrent _periodic_db_writes
        if self._decision_timer_unsub is not None:
            self._decision_timer_unsub()
            self._decision_timer_unsub = None
        # EC-OUTAGE-LEDGER: cancel the sweep timers + any in-flight sweep.
        _ledger = getattr(self, "_outage_ledger", None)
        if _ledger is not None:
            try:
                _ledger.cancel()
            except Exception:  # noqa: BLE001
                _LOGGER.debug("outage ledger cancel raised", exc_info=True)
        # SolarFollowController D1 — cancel the modulation timer + any
        # outstanding async_call_later verify handles (Bug Class #38).
        if self._solar_follow_timer_unsub is not None:
            try:
                self._solar_follow_timer_unsub()
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "solar-follow timer unsub raised (swallowed)", exc_info=True,
                )
            self._solar_follow_timer_unsub = None
        if self._solar_follow is not None:
            try:
                self._solar_follow.cancel_all()
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "solar-follow cancel_all raised (swallowed)", exc_info=True,
                )
        # v5.17.3 D1: cancel the anticipatory TOU-boundary listener too.
        # Stored separately from `_unsub_listeners` (mirrors the periodic
        # timer pattern) so re-setup after teardown can re-arm cleanly.
        if self._tou_boundary_unsub is not None:
            try:
                self._tou_boundary_unsub()
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "TOU boundary unsub raised (swallowed)", exc_info=True,
                )
            self._tou_boundary_unsub = None
        self._cancel_dp_must_start_by_timer()
        if getattr(self, "_ec_stopping", False) is True:
            sf = getattr(self, "_solar_follow", None)
            if sf is not None:
                sf._stopped = True  # noqa: SLF001 — scheduled ticks no-op
        try:
            verifier = getattr(self, "_write_verifier", None)
            if verifier is not None:
                verifier.cancel_all()
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "write_verifier.cancel_all raised (swallowed)", exc_info=True,
            )

    async def async_teardown(self) -> None:
        """Tear down — cancel decision timer first to prevent races, then persist."""
        # EC-SHUTDOWN-SAVE-AFTER-WRITER-CLOSED-1: drop the Stage-1 job.
        if self._stop_save_unsub is not None:
            try:
                self._stop_save_unsub()
            except Exception:  # noqa: BLE001 — already removed
                _LOGGER.debug("EC stop-save job unsub raised", exc_info=True)
            self._stop_save_unsub = None
        # Helper sets _utility_stats_closed first (EC-BILL B-L3) and cancels
        # every timer before any await below.
        self._cancel_actuation_timers()
        try:
            _rm = getattr(self, "_rte_measurer", None)
            if _rm is not None:
                _rm.cancel()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("RTE measurer cancel failed", exc_info=True)
        # R3b (F7 every-off-path): unload / EC disable → best-effort DTG OFF.
        try:
            await self._disarm_dtg_bounded()
        except Exception:  # noqa: BLE001 — never break teardown
            _LOGGER.warning("DTG disarm at teardown failed", exc_info=True)
        # Persist unless the Stage-1 stop job already did (no double-write).
        if not self._stop_persist_done:
            self._stop_persist_done = True
            await self._async_persist_state()
        # B-M1 / C-C7 fix-up: reset the optimizer-intent unsub handle so
        # re-setup after teardown re-subscribes cleanly (the double-
        # subscribe guard reads ``if self._optimizer_intent_unsub is None``).
        # The actual unsub call happens in ``_cancel_listeners`` because
        # the handle is appended to ``self._unsub_listeners`` at setup.
        self._optimizer_intent_unsub = None
        # v5.15.x fix-up B-HIGH-3 (Bug Class #38) — cancel any pending
        # WriteVerifier delayed checks so their async_call_later handles
        # do not fire after the coordinator is gone.
        try:
            verifier = getattr(self, "_write_verifier", None)
            if verifier is not None:
                verifier.cancel_all()
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "write_verifier.cancel_all raised (swallowed)", exc_info=True,
            )
        # Fix-up B6-low (Batch 5) — cancel a pending dp_eval log task if
        # in-flight. Prevents a late DB write firing against a torn-down
        # DB / hass instance.
        try:
            _dp_task = getattr(self, "_dp_eval_last_task", None)
            if _dp_task is not None and not _dp_task.done():
                _dp_task.cancel()
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "dp_eval_last_task cancel raised (swallowed)", exc_info=True,
            )
        # EC-BILL-UTILITY-DIVERGENCE-FROM-STATS-1 (Rev 2 L3): cancel an
        # in-flight utility-statistics refresh (same slot idiom as above).
        self._cancel_utility_refresh()
        self._cancel_listeners()
        _LOGGER.info("Energy Coordinator stopped")

    # =========================================================================
    # Public accessors for sensors
    # =========================================================================

    @property
    def tou_engine(self) -> TOURateEngine:
        """Return the TOU rate engine."""
        return self._tou

    @property
    def battery_strategy(self) -> BatteryStrategy:
        """Return the battery strategy."""
        return self._battery

    # v4.2.10: Runtime toggle properties for EC device switches
    @property
    def arbitrage_enabled(self) -> bool:
        """Whether grid arbitrage is active."""
        return self._battery._arbitrage_enabled

    @arbitrage_enabled.setter
    def arbitrage_enabled(self, value: bool) -> None:
        self._battery._arbitrage_enabled = value
        # Pass-2 P2A-MED-1: reset attain latch when the toggle flips.
        # Stale `_attain_state` after a mid-attain disable+re-enable would
        # resume CHARGE with no entry re-evaluation (stale economics).
        self._battery._attain_state = "inactive"
        self._battery._attain_drift_logged = False
        self._battery._attain_charging_ticks = 0
        # Clear the rate-window so the next ENTRY re-seeds cleanly.
        self._battery._attain_soc_history.clear()
        _LOGGER.info("Energy arbitrage: %s", "enabled" if value else "disabled")

    @property
    def ev_tou_enabled(self) -> bool:
        """Whether EV TOU management is active (bidirectional, widened semantics).

        v<next> WS2: this flag now gates BOTH directions of TOU-driven EVSE
        behavior:
        - ON (default): URA pauses the EVSE during peak/mid_peak periods AND
          ensures the EVSE is ON during off_peak (proactive turn-on), unless a
          carry-over guard fires (battery drain / fill-priority / grid-cap /
          arbitrage) or the admin force-charge override is active.
        - OFF: URA disables BOTH directions — no TOU pause during peak, AND
          no proactive turn-on during off_peak. Manual switch control is
          unconstrained by TOU intent.

        Legacy phrasing ("pause/resume") referred to a resume-only off-peak
        branch that only un-paused URA's own pauses; that semantic was
        widened in WS2 to ensure-on (operator decision 1).
        """
        return self._ev_tou_enabled

    @ev_tou_enabled.setter
    def ev_tou_enabled(self, value: bool) -> None:
        self._ev_tou_enabled = value
        _LOGGER.info("EV TOU management: %s", "enabled" if value else "disabled")

    @property
    def dynamic_preset_enabled(self) -> bool:
        """Whether the Dynamic Preset Override Source is active (v4.7.1 Cycle B)."""
        return self._dynamic_preset_enabled

    @dynamic_preset_enabled.setter
    def dynamic_preset_enabled(self, value: bool) -> None:
        self._dynamic_preset_enabled = value
        _LOGGER.info("Dynamic preset overrides: %s", "enabled" if value else "disabled")

    @property
    def offpeak_drain_targets(self) -> dict[str, int]:
        """Current off-peak drain SOC targets by solar quality."""
        return self._battery._drain_targets

    def _check_threshold_ladder(self) -> None:
        """v4.3.0 D3 / v4.5.0 D2: log a WARNING when the ladder is violated.

        EC-SOC-LADDER-XVALIDATE-1 (runtime guard):
          - config-flow save-time validation blocks operator-set inversions,
            but several thresholds are live Number entities that can invert
            WITHOUT a config-flow save. Detect those inversions at decision
            time and emit an anomaly (rate-limited) so the state is visible
            in NM instead of only in the logs. Ships alongside a
            :meth:`safely_ordered_ladder` accessor that consumers can adopt
            to clamp to a safe conservative ordering.
        """
        from datetime import timedelta
        from homeassistant.util import dt as dt_util
        from .energy_const import validate_threshold_ladder
        # Pull the live threshold values from the runtime attrs (the same
        # instance state the decision paths read on each tick).
        fill_priority = getattr(self, "_fill_priority_soc", None)
        excess_solar = getattr(self, "_excess_solar_soc", None)
        ev_drain = getattr(self, "_ev_battery_drain_soc", None)
        inclement_floor = None
        try:
            _inc = self._battery._inclement_config()  # noqa: SLF001
            inclement_floor = int(_inc.get("partial_hold_reserve_floor"))
        except Exception:  # noqa: BLE001
            inclement_floor = None
        result = validate_threshold_ladder(
            self._battery.reserve_soc,
            self._battery._drain_targets,
            arbitrage_trigger=None,
            peak_buffer_target=self._battery._peak_buffer_target,
            fill_priority_soc=fill_priority,
            excess_solar_soc=excess_solar,
            ev_battery_drain_soc=ev_drain,
            inclement_partial_hold_reserve_floor=inclement_floor,
        )
        if result is None:
            return
        code, message = result
        _LOGGER.warning("Threshold ladder violated: %s", message)
        # Rate-limit anomaly emissions to once per code per hour (mirrors
        # the divergence emitter pattern in energy_battery.py:1036).
        now = dt_util.utcnow()
        emits = getattr(self, "_ladder_anomaly_last", None)
        if emits is None:
            emits = {}
            self._ladder_anomaly_last = emits
        last = emits.get(code)
        if last is not None and (now - last) < timedelta(hours=1):
            return
        try:
            from ..const import DOMAIN
            from .anomaly_event import (
                AnomalyEvent, AnomalySeverity, AnomalyType, build_context_json,
            )
            db = self.hass.data.get(DOMAIN, {}).get("database")
            if db is None:
                # B4 fix-up: DO NOT stamp the 1h rate-limit window when we
                # could not actually emit (boot-time: DB not yet in hass.data).
                # Stamping here would swallow the first real violation
                # silently for an hour.
                return
            # Stamp only after we know we're about to emit.
            emits[code] = now
            payload = build_context_json(
                source_signal="threshold_ladder_check",
                extra={
                    "code": code,
                    "message": message,
                    "reserve_soc": self._battery.reserve_soc,
                    "fill_priority_soc": fill_priority,
                    "excess_solar_soc": excess_solar,
                    "ev_battery_drain_soc": ev_drain,
                    "inclement_partial_hold_reserve_floor": inclement_floor,
                    "drain_targets": dict(self._battery._drain_targets),
                    "peak_buffer_target": self._battery._peak_buffer_target,
                },
            )
            evt = AnomalyEvent(
                coordinator="energy",
                type="threshold_ladder_violation",
                severity=AnomalySeverity.WARNING,
                anomaly_type=AnomalyType.POINT_IN_TIME,
                detected_at=now.isoformat(),
                payload=payload,
            )
            _task = self.hass.async_create_task(db.save_anomaly_event(evt))

            def _discard(t: Any) -> None:  # noqa: E306
                try:
                    exc = t.exception()
                    if exc is not None:
                        _LOGGER.debug(
                            "ladder anomaly save failed: %s", exc,
                        )
                except Exception:  # noqa: BLE001
                    pass
            _task.add_done_callback(_discard)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("ladder anomaly emit failed (swallowed)", exc_info=True)

    def safely_ordered_ladder(self) -> dict[str, int | None]:
        """Return a safe-ordered view of the CONSUMED cross-field pairs.

        SCOPE (EC-SOC-LADDER-XVALIDATE-1 D1 — reviewer-corrected): this
        accessor clamps ONLY the two cross-field pairs that have LIVE
        CONSUMERS today. It does NOT enforce #1/#2/#6 — those are
        enforced (or not) at battery/inclement-side seams:
          * Invariant #1 (drain_targets monotone, >= reserve): clamped at
            the single decision seam
            ``BatteryStrategy._get_offpeak_drain_target`` (via
            ``_effective_drain_targets``; the raw dict is untouched).
          * Invariant #2 (peak_buffer_target > top-drain): DETECT-ONLY.
            Clamp design parked in
            docs/planning/PLANNING_ec_soc_ladder_full_wiring.md §D2;
            revival trigger = any ``threshold_ladder_violation`` with the
            #2 code.
          * Invariant #6 (inclement floor >= reserve): emission and the
            recoverability math both use
            ``InclementFusion._partial_floor_value`` (max(reserve, floor)).
        Operator values CAN still be inverted (Numbers are independent);
        consumers act on clamped values while
        :meth:`_check_threshold_ladder` reads the RAW values so the
        anomaly still fires (detect-AND-clamp, never detect-and-swallow).

        Clamps applied:
          * Invariant #4: ``fill_priority_soc`` clamped DOWN to
            ``excess_solar_soc`` when above (so the fill band still ends
            where excess-solar begins).
          * Invariant #5: ``ev_battery_drain_soc`` raised UP to
            ``reserve_soc`` when below (EV drain-pause floor cannot go
            below the safety reserve).

        Display surfaces (``ev_status`` / ``get_energy_summary`` /
        NM-trip message) route through this accessor too, so a rendered
        target-SOC never disagrees with the actuation-tick decision.
        Truly raw (unclamped) attrs remain accessible via the property
        getters for callers that intentionally want the operator-set
        value (e.g. options-flow round-trip, validator input).
        """
        reserve = int(getattr(self._battery, "reserve_soc", 0) or 0)
        fill_priority = getattr(self, "_fill_priority_soc", None)
        excess_solar = getattr(self, "_excess_solar_soc", None)
        ev_drain = getattr(self, "_ev_battery_drain_soc", None)
        # Invariant #5: ev_drain cannot go below reserve.
        if ev_drain is not None and int(ev_drain) < reserve:
            ev_drain = reserve
        # Invariant #4: fill_priority cannot exceed excess_solar (clamp
        # fill_priority DOWN so the fill band still ends where excess-
        # solar begins).
        if (
            fill_priority is not None
            and excess_solar is not None
            and int(fill_priority) > int(excess_solar)
        ):
            fill_priority = int(excess_solar)
        return {
            "reserve_soc": reserve,
            "fill_priority_soc": fill_priority,
            "excess_solar_soc": excess_solar,
            "ev_battery_drain_soc": ev_drain,
        }

    def set_offpeak_drain(self, quality: str, value: int) -> None:
        """Update a single off-peak drain target at runtime."""
        # REV 4 B: "very_poor" is retired (follows Poor); a stale options
        # dispatch for it is rejected here like any unknown quality.
        valid = {"excellent", "good", "moderate", "poor"}
        if quality not in valid:
            _LOGGER.warning("Invalid drain quality '%s' — must be one of %s", quality, valid)
            return
        self._battery._drain_targets[quality] = value
        if quality == "poor":
            self._battery._drain_targets["very_poor"] = value
        _LOGGER.info("Off-peak drain %s set to %d%%", quality, value)
        self._check_threshold_ladder()

    def set_solar_follow_confirm(self, value: int) -> None:
        """Update SolarFollowController up-min-ticks knob (D1.10).

        Mirrors ``set_offpeak_drain``: writes the live attr on the
        controller so the next tick observes the new value. No-op safely
        when the controller is absent (feature dormant / test harness).
        """
        try:
            v = int(value)
        except (TypeError, ValueError):
            _LOGGER.warning("Invalid solar-follow confirm value %r", value)
            return
        if v < 1 or v > 10:
            _LOGGER.warning(
                "solar-follow confirm out of range 1-10: %d — clamping", v,
            )
            v = max(1, min(10, v))
        if self._solar_follow is None:
            return
        self._solar_follow._up_min_ticks = v  # noqa: SLF001
        _LOGGER.info("Excess Solar Confirm set to %d ticks", v)

    @property
    def peak_buffer_target(self) -> int:
        """v4.5.0 D2: Current peak buffer target (replaces arbitrage_target).

        EC strategy revision b1 (F2, CAP): the OPERATOR value (Number
        round-trip). The effective (need-sized) target is
        `BatteryStrategy.effective_peak_buffer_target`.
        """
        return self._battery._peak_buffer_target

    # ── EC strategy revision b1 knobs (rung 3) ──────────────────────────
    @property
    def buffer_need_enabled(self) -> bool:
        """"Smart Battery Fill" (REV 4 B: R1 + R2 in ONE switch). OFF = cap
        everywhere AND drain as before."""
        return self._battery._buffer_need_enabled

    @buffer_need_enabled.setter
    def buffer_need_enabled(self, value: bool) -> None:
        self._battery._buffer_need_enabled = bool(value)
        # REV 4 B: the same switch drives R1 (no off-peak drain of energy a
        # scheduled refill replaces).
        self.prepeak_preserve_enabled = bool(value)

    @property
    def prepeak_preserve_enabled(self) -> bool:
        """R1 kill switch (switch entity attr). OFF = drain as before."""
        return self._battery._prepeak_preserve_enabled

    @prepeak_preserve_enabled.setter
    def prepeak_preserve_enabled(self, value: bool) -> None:
        self._battery._prepeak_preserve_enabled = bool(value)
        if not value:
            self._battery._r1_latch = None

    @property
    def buffer_need_margin(self) -> float:
        return self._battery._buffer_need_margin

    def set_buffer_need_margin(self, value) -> None:
        """R2 forecast-error cushion, clamped to [MIN, MAX]; junk/None →
        default."""
        from .energy_const import (
            DEFAULT_ENERGY_BUFFER_NEED_MARGIN,
            MAX_ENERGY_BUFFER_NEED_MARGIN,
            MIN_ENERGY_BUFFER_NEED_MARGIN,
        )
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = float(DEFAULT_ENERGY_BUFFER_NEED_MARGIN)
        if v != v:  # NaN
            v = float(DEFAULT_ENERGY_BUFFER_NEED_MARGIN)
        v = max(float(MIN_ENERGY_BUFFER_NEED_MARGIN),
                min(float(MAX_ENERGY_BUFFER_NEED_MARGIN), v))
        self._battery._buffer_need_margin = v

    # ── EC strategy revision build 2 — R3b knobs (rung 3) ──
    @property
    def peak_export_enabled(self) -> bool:
        """Kill switch "Summer Peak Export" (default OFF until B0 = go)."""
        return self._battery._peak_export_enabled

    @peak_export_enabled.setter
    def peak_export_enabled(self, value: bool) -> None:
        self._battery._peak_export_enabled = bool(value)

    @staticmethod
    def _clamp_opt(value, default, lo, hi, cast=float):
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = float(default)
        if v != v:  # NaN
            v = float(default)
        return cast(max(float(lo), min(float(hi), v)))

    def set_peak_export_floor(self, value) -> None:
        """R3b export floor (options, Advanced); junk/None → default 20."""
        from .energy_const import (
            MAX_ENERGY_PEAK_EXPORT_FLOOR, MIN_ENERGY_PEAK_EXPORT_FLOOR,
            PEAK_EXPORT_FLOOR_PCT,
        )
        self._battery._peak_export_floor = self._clamp_opt(
            value, PEAK_EXPORT_FLOOR_PCT, MIN_ENERGY_PEAK_EXPORT_FLOOR,
            MAX_ENERGY_PEAK_EXPORT_FLOOR, int,
        )

    def set_export_need_margin(self, value) -> None:
        """R3b peak-guard margin (options, Advanced); junk/None → the
        PEAK_EXPORT_NEED_MARGIN default."""
        from .energy_const import (
            MAX_ENERGY_EXPORT_NEED_MARGIN, MIN_ENERGY_EXPORT_NEED_MARGIN,
            PEAK_EXPORT_NEED_MARGIN,
        )
        self._battery._export_need_margin = self._clamp_opt(
            value, PEAK_EXPORT_NEED_MARGIN, MIN_ENERGY_EXPORT_NEED_MARGIN,
            MAX_ENERGY_EXPORT_NEED_MARGIN,
        )

    def set_battery_rte(self, value) -> None:
        """Battery round-trip efficiency (rung 3 Number), clamped to
        [MIN, MAX]; junk/None/NaN → ARBITRAGE_RTE (the fallback default)."""
        from .energy_const import (
            ARBITRAGE_RTE, MAX_ENERGY_BATTERY_RTE, MIN_ENERGY_BATTERY_RTE,
        )
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = float(ARBITRAGE_RTE)
        if v != v:
            v = float(ARBITRAGE_RTE)
        self._battery._rte = max(float(MIN_ENERGY_BATTERY_RTE),
                                 min(float(MAX_ENERGY_BATTERY_RTE), v))

    async def _dtg_reconcile_tick(self) -> None:
        """R3b: the ONE DTG reconcile per decision cycle (called from the
        cycle's ``finally``). Reads the capture taken right after
        determine_mode (entry-reset to OFF at cycle start), then pushes the
        leg's configured/healthy state back to the strategy for the next
        tick's export_planned_today. Inert (no service call, no state read
        beyond the configured switch) when the DTG switch is not
        configured. Never raises."""
        from homeassistant.util import dt as dt_util
        dtg = getattr(self, "_dtg", None)
        battery = getattr(self, "_battery", None)
        if dtg is None or battery is None:
            return
        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 Table A/B: no battery → no DTG schedule
            # write and no DTG page.
            return
        now = dt_util.now()
        capture = getattr(self, "_dtg_tick_capture", None) or (False, None, "none")
        # Fix-up D-HIGH-2 / B-MED-1: a stopping / torn-down EC never arms.
        if (
            getattr(self, "_ec_stopping", False) is True
            or getattr(dtg, "closed", False) is True
        ):
            capture = (False, None, "stopping")
        # Fix-up B-LOW-3: the same now / now + DTG_ARM_AHEAD_S probe as
        # BatteryStrategy.dtg_desired, for both the ON gate and the trip-wire.
        from .energy_const import DTG_ARM_AHEAD_S
        from datetime import timedelta as _td
        in_peak = False
        try:
            for _t in (now, now + _td(seconds=max(0, int(DTG_ARM_AHEAD_S)))):
                if (
                    self._tou.get_season(_t) == "summer"
                    and self._tou.get_current_period(_t) == "peak"
                ):
                    in_peak = True
        except Exception:  # noqa: BLE001
            in_peak = False
        if dtg.configured:
            # B-LOW-1 marker: restored once, lazily, before the first
            # reconcile (not a boot restore step: one tiny KV read).
            if not getattr(self, "_dtg_armed_day_loaded", False):
                self._dtg_armed_day_loaded = True
                await self._restore_dtg_armed_day()
            await dtg.reconcile(
                now, capture,
                observation_mode=bool(getattr(self, "_observation_mode", False)),
                in_summer_peak=in_peak,
                feature_enabled=bool(
                    getattr(battery, "_peak_export_enabled", False)),
            )
            await self._save_dtg_armed_day(dtg)
        battery._dtg_configured = dtg.configured  # noqa: SLF001
        battery._dtg_leg_healthy = dtg.healthy(now.date())  # noqa: SLF001
        self._export_load_shed_tripwire(now, capture)
        await self._export_zero_fire_tripwire(now, capture, in_peak)

    # Skip reason -> what the operator should check (zero-fire NM text).
    _EXPORT_ZERO_FIRE_HINTS = {
        "dtg_not_configured": "the Enphase discharge-to-grid entities in the energy options",
        "dtg_leg_unhealthy": "the Enphase DTG switch / limit entities (writes not landing)",
        "wear_gate": "the export wear gate (battery cycle budget)",
        "inclement": "the inclement-weather hold (storm watch keeps the battery full)",
        "soc_untrusted": "the battery SOC source (Envoy) health",
        "no_summer_peak_today": "the TOU rate plan's summer peak hours",
        "stopping": "the energy coordinator lifecycle",
    }

    async def _export_zero_fire_tripwire(self, now, capture, in_peak) -> None:
        """Summer Peak Export zero-fire trip-wire (fire-check rule).

        Inert unless Summer Peak Export is ON and the TOU season is summer
        (no NM, no KV read/write otherwise). A local day enters the streak
        only if at least one decision tick fell inside summer peak (HA-down
        days neither count nor reset). The day is closed at the first tick
        after its peak (or on a later day): armed (``dtg.armed_day`` == day)
        resets the streak to 0 and re-arms the NM; not armed adds 1. At
        EXPORT_ZERO_FIRE_DAYS one medium NM names the most frequent skip
        reason; at most once per streak. Persisted once per day close.
        Never raises."""
        try:
            battery = self._battery
            if not getattr(battery, "_peak_export_enabled", False):
                return
            if self._tou.get_season(now) != "summer":
                return
            st = self.__dict__.get("_export_zf")
            if st is None:
                st = {"streak": 0, "last_closed": None, "reasons": {},
                      "notified": False, "pending": None,
                      "pending_reasons": {}}
                self._export_zf = st
                await self._restore_export_zero_fire(st)
            today = now.date()
            armed_day = getattr(getattr(self, "_dtg", None), "armed_day", None)
            pend = st["pending"]
            # Review M1: remember an arm the moment it is seen, so a day that
            # exports only in a later peak window (two-window plans) or whose
            # arm is overwritten before the close still counts as armed.
            if pend is not None and armed_day == pend:
                st["pending_armed"] = True
            # Close a day only once the local date has moved on (not at the
            # first peak edge), so every peak window of the day is seen.
            if pend is not None and pend < today:
                await self._close_export_zero_fire_day(
                    st, pend, bool(st.get("pending_armed")))
            if in_peak and (st["last_closed"] is None or today > st["last_closed"]):
                if st["pending"] != today:
                    st["pending"] = today
                    st["pending_reasons"] = {}
                    st["pending_armed"] = armed_day == today
                # Reasons of an armed day are discarded at close (reset).
                reason = str(capture[2]) if capture else "none"
                if reason == "not_planned":
                    reason = str(getattr(battery, "_tick_export_reason", None)
                                 or reason)
                pr = st["pending_reasons"]
                pr[reason] = pr.get(reason, 0) + 1
        except Exception:  # noqa: BLE001
            _LOGGER.debug("export zero-fire trip-wire failed", exc_info=True)

    async def _close_export_zero_fire_day(self, st, day, armed) -> None:
        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 Table A: battery-only page; no battery
            # configured → nothing to report.
            return
        from .energy_const import EXPORT_ZERO_FIRE_DAYS, EXPORT_ZERO_FIRE_STALE_DAYS
        # Review L1: a streak (and its sent-NM latch) does not survive a gap
        # longer than a season break; next summer starts clean.
        lc = st["last_closed"]
        if lc is not None and (day - lc).days > int(EXPORT_ZERO_FIRE_STALE_DAYS):
            st["streak"] = 0
            st["reasons"] = {}
            st["notified"] = False
        if armed:
            st["streak"] = 0
            st["reasons"] = {}
            st["notified"] = False
        else:
            st["streak"] += 1
            for r, n in st["pending_reasons"].items():
                st["reasons"][r] = st["reasons"].get(r, 0) + n
        st["last_closed"] = day
        st["pending"] = None
        st["pending_reasons"] = {}
        st["pending_armed"] = False
        top = (max(st["reasons"].items(), key=lambda kv: kv[1])[0]
               if st["reasons"] else None)
        battery = self._battery
        battery._export_zero_fire_streak = st["streak"]  # noqa: SLF001
        battery._export_zero_fire_reason = top  # noqa: SLF001
        if st["streak"] >= int(EXPORT_ZERO_FIRE_DAYS) and not st["notified"]:
            st["notified"] = True
            hint = self._EXPORT_ZERO_FIRE_HINTS.get(
                top, "the Summer Peak Export diagnostics (peak_export_reason, dtg_reason)")
            self.hass.async_create_task(self._send_nm_alert(
                title=f"Summer peak export has not run in {st['streak']} days",
                message=(
                    f"Summer Peak Export is on, but the battery has not exported "
                    f"at peak for {st['streak']} summer days. Most frequent skip "
                    f"reason: {top or 'unknown'}. Check {hint}."
                ),
                severity="medium",
            ))
        await self._save_export_zero_fire(st)

    async def _save_export_zero_fire(self, st) -> None:
        db = getattr(getattr(self, "hass", None), "data", {}).get(_DOMAIN, {}).get("database")
        if db is None:
            return
        import json as _json
        from .energy_const import EXPORT_ZERO_FIRE_STATE_KEY
        try:
            await db.save_energy_state(EXPORT_ZERO_FIRE_STATE_KEY, _json.dumps({
                "streak": st["streak"],
                "last_closed": st["last_closed"].isoformat() if st["last_closed"] else None,
                "reasons": st["reasons"], "notified": st["notified"],
            }))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("export zero-fire save failed", exc_info=True)

    async def _restore_export_zero_fire(self, st) -> None:
        db = getattr(getattr(self, "hass", None), "data", {}).get(_DOMAIN, {}).get("database")
        if db is None:
            return
        import json as _json
        from datetime import date as _date
        from .energy_const import EXPORT_ZERO_FIRE_STATE_KEY
        try:
            raw = await db.restore_energy_state(EXPORT_ZERO_FIRE_STATE_KEY)
            if not raw:
                return
            d = _json.loads(raw)
            st["streak"] = int(d.get("streak") or 0)
            lc = d.get("last_closed")
            st["last_closed"] = _date.fromisoformat(lc) if lc else None
            st["reasons"] = {str(k): int(v) for k, v in (d.get("reasons") or {}).items()}
            st["notified"] = bool(d.get("notified"))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("export zero-fire restore failed", exc_info=True)

    async def _save_dtg_armed_day(self, dtg) -> None:
        """Persist the "armed by URA" day on change only (one write/day)."""
        day = getattr(dtg, "armed_day", None)
        if day is None or day == getattr(self, "_dtg_armed_day_saved", None):
            return
        db = getattr(getattr(self, "hass", None), "data", {}).get(_DOMAIN, {}).get("database")
        if db is None:
            return
        from .energy_const import DTG_ARMED_DAY_STATE_KEY
        try:
            await db.save_energy_state(DTG_ARMED_DAY_STATE_KEY, day.isoformat())
            self._dtg_armed_day_saved = day
        except Exception:  # noqa: BLE001
            _LOGGER.debug("DTG armed-day save failed", exc_info=True)

    async def _restore_dtg_armed_day(self) -> None:
        """Boot: restore the "armed by URA" day into the reconciler."""
        dtg = getattr(self, "_dtg", None)
        db = getattr(getattr(self, "hass", None), "data", {}).get(_DOMAIN, {}).get("database")
        if dtg is None or db is None:
            return
        from datetime import date as _date
        from .energy_const import DTG_ARMED_DAY_STATE_KEY
        try:
            raw = await db.restore_energy_state(DTG_ARMED_DAY_STATE_KEY)
            if raw:
                dtg.armed_day = _date.fromisoformat(str(raw).strip())
                self._dtg_armed_day_saved = dtg.armed_day
        except Exception:  # noqa: BLE001
            _LOGGER.debug("DTG armed-day restore failed", exc_info=True)

    async def _disarm_dtg_bounded(self) -> None:
        """Fix-up B-MED-2: HA stop is an off path. Bounded; never raises."""
        dtg = getattr(self, "_dtg", None)
        if dtg is None:
            return
        from homeassistant.util import dt as dt_util
        from .energy_const import DTG_STOP_DISARM_TIMEOUT_S
        battery = getattr(self, "_battery", None)
        try:
            async with asyncio.timeout(DTG_STOP_DISARM_TIMEOUT_S):
                await dtg.async_disarm(
                    dt_util.now(),
                    feature_enabled=bool(
                        getattr(battery, "_peak_export_enabled", False)),
                )
        except TimeoutError:
            _LOGGER.warning("DTG disarm at stop timed out")
        except Exception:  # noqa: BLE001
            _LOGGER.warning("DTG disarm at stop failed", exc_info=True)

    def _export_load_shed_tripwire(self, now, capture) -> None:
        """Plan F4 trip-wire: a load-shed ACTIVATION (rising edge) on a day
        the DTG export ran is counted; one low NM per rolling 7 days with > 0
        (then raise the export floor, rung-1 PEAK_EXPORT_FLOOR_PCT). RAM-only:
        a restart restarts the week's count. Inert while export never runs
        (Summer Peak Export OFF / outside summer). Never raises."""
        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 Table A: battery-only page; no battery
            # configured → nothing to report.
            return
        try:
            st = self.__dict__.setdefault("_export_shed", {
                "export_days": set(), "events": [], "prev_active": False,
                "last_notified": None,
            })
            today = now.date()
            if capture and capture[0]:
                st["export_days"].add(today)
            active = bool(self.load_shedding_active)
            if active and not st["prev_active"] and today in st["export_days"]:
                st["events"].append(today)
            st["prev_active"] = active
            st["events"] = [d for d in st["events"] if (today - d).days < 7]
            st["export_days"] = {d for d in st["export_days"] if (today - d).days < 7}
            # Fix-up B-LOW-2: dedup over a rolling 7 days, not the ISO week.
            last = st.get("last_notified")
            if st["events"] and (last is None or (today - last).days >= 7):
                st["last_notified"] = today
                self.hass.async_create_task(self._send_nm_alert(
                    title="Load shedding on battery export days",
                    message=(
                        f"Load shedding started {len(st['events'])} time(s) "
                        "this week on days the battery exported at peak. "
                        "Consider a higher export floor."
                    ),
                    severity="low",
                ))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("export load-shed trip-wire failed", exc_info=True)

    async def _refresh_peak_export_forecast(self, now) -> None:
        """R3b peak-guard producer: per-hour mean true net load of today's
        summer peak hours over the previous FORECAST_PERIOD_MIX_DAYS days
        (same producer as R2, one-hour windows). Runs only while the export
        switch is ON and today has a summer peak hour (winter/shoulder: no DB
        read — byte-identical). Once per local day per success."""
        from datetime import timedelta as _td
        from homeassistant.util import dt as _dtu
        from .energy_const import (
            BATTERY_CAPACITY_KWH,
            FORECAST_PERIOD_MIX_DAYS, FORECAST_PERIOD_MIX_MIN_DAYS,
        )
        from .energy_forecast_tomorrow import (
            local_day_bounds_utc_naive, window_net_load_forecast,
        )
        battery = self._battery
        if not battery._peak_export_enabled:
            return
        hours = battery._summer_peak_hours_left_today(now)
        if not hours:
            return
        today = _dtu.as_local(now).date()
        fc = battery._peak_export_forecast
        if fc is not None and fc.get("date") == today and fc.get("hourly"):
            return
        database = self.hass.data.get(_DOMAIN, {}).get("database")
        if database is None:
            return
        since, _ = local_day_bounds_utc_naive(today - _td(days=FORECAST_PERIOD_MIX_DAYS))
        rows = list(await database.get_energy_history_window_rows(since))
        capacity = battery._battery_capacity_kwh() or float(BATTERY_CAPACITY_KWH)
        hourly: dict[int, float] = {}
        min_days = None
        for h in sorted({x.hour for x in hours}):
            kwh, days = window_net_load_forecast(
                rows, start_hour=h, end_hour=h + 1, today=today,
                days=FORECAST_PERIOD_MIX_DAYS, min_days=FORECAST_PERIOD_MIX_MIN_DAYS,
                capacity_kwh=capacity, rte=battery.round_trip_efficiency,
            )
            min_days = days if min_days is None else min(min_days, days)
            if kwh is None:
                hourly = {}
                break
            hourly[h] = float(kwh)
        battery.set_peak_export_forecast(today, hourly or None, min_days or 0, now)
        _LOGGER.info("Peak export (R3b) hourly net-load forecast %s over %s day(s)",
                     hourly or None, min_days)

    def set_peak_buffer_target(self, value: int) -> None:
        """v4.5.0 D2: Update the peak buffer SOC target at runtime."""
        v = int(value)
        self._battery._peak_buffer_target = v
        _LOGGER.info("Peak buffer target set to %d%%", v)
        self._check_threshold_ladder()

    @property
    def arbitrage_charge_lead_time_min(self) -> int:
        """v4.5.0 D2: Current arbitrage charge lead time (minutes)."""
        return self._battery._arbitrage_charge_lead_time_min

    def set_arbitrage_charge_lead_time(self, value: int) -> None:
        """v4.5.0 D2: Update charge lead time at runtime.

        Backstop clamp + WARN log when out of [MIN, MAX]. The number
        entity already enforces these via native_min/max but a
        programmatic caller (or a stale RestoreEntity value) could try
        to write through.
        """
        from .energy_const import (
            MAX_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
            MIN_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
        )
        try:
            v = int(value)
        except (TypeError, ValueError):
            _LOGGER.warning(
                "Arbitrage charge lead time: invalid value %r — ignored", value
            )
            return
        clamped = max(
            MIN_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
            min(MAX_ARBITRAGE_CHARGE_LEAD_TIME_MIN, v),
        )
        if clamped != v:
            _LOGGER.warning(
                "Arbitrage charge lead time %d outside [%d, %d] — clamped to %d",
                v,
                MIN_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
                MAX_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
                clamped,
            )
        self._battery._arbitrage_charge_lead_time_min = clamped
        _LOGGER.info("Arbitrage charge lead time set to %d min", clamped)

    @property
    def ev_battery_drain_soc(self) -> int:
        """Current EV battery-drain pause threshold (v4.3.3)."""
        return self._ev_battery_drain_soc

    def set_ev_charge_onset_enabled(self, value: bool) -> None:
        """Rev 6 D-A — master enable for the overnight charge-onset gate.

        Fans out to BOTH `EVChargerController` and `SmartPlugController`
        so the EV site (~2198) and the plug site (~3621) cannot drift.
        Routed via `_EC_SETTER_DISPATCH` from options-update, and by
        `ECEVChargeOnsetEnabledSwitch` on toggle. The switch factory's
        `is_on` reads `coord._ev_charge_onset_enabled` so we mirror
        the boolean here as well; both controller copies + this coord
        copy MUST be updated in lockstep by this single setter.
        """
        v = bool(value)
        # Coord-level mirror (read by the switch factory's `is_on`).
        self._ev_charge_onset_enabled = v
        try:
            if self._ev is not None:
                self._ev.set_ev_charge_onset_enabled(v)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("EV set_ev_charge_onset_enabled swallowed", exc_info=True)
        try:
            if getattr(self, "_smart_plugs", None) is not None:
                self._smart_plugs.set_ev_charge_onset_enabled(v)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Plug set_ev_charge_onset_enabled swallowed", exc_info=True)
        _LOGGER.info("EV charge-onset enable (fan-out) set to %s", v)

    @property
    def ev_charge_onset_enabled(self) -> bool:
        """Live view of the enable (reads EV side; both fan-out identically)."""
        ev = getattr(self, "_ev", None)
        return bool(getattr(ev, "_ev_charge_onset_enabled", True)) if ev else True

    @property
    def ev_charge_onset_time(self):
        """Live view of the onset HH:MM string (or None if unset/malformed)."""
        ev = getattr(self, "_ev", None)
        return getattr(ev, "_ev_charge_onset_time", None) if ev else None

    def set_ev_charge_onset_time(self, value: str | None) -> None:
        """Set the overnight EV charge-onset gate HH:MM (evse-charge-onset).

        Fans out to both `EVChargerController` and `SmartPlugController`;
        both consume it in `_charge_onset_reached` (session-anchored gate
        on the OVERNIGHT `battery_out_of_capacity` leg only — daytime
        `soc_recovered` leg stays ungated). Blank/None ⇒ gate disabled,
        baseline byte-identical behavior. Routed via `_EC_SETTER_DISPATCH`.
        """
        v = value if value else None
        try:
            if self._ev is not None:
                self._ev.set_ev_charge_onset_time(v)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("EV set_ev_charge_onset_time swallowed", exc_info=True)
        try:
            if getattr(self, "_smart_plugs", None) is not None:
                self._smart_plugs.set_ev_charge_onset_time(v)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Plug set_ev_charge_onset_time swallowed", exc_info=True)
        _LOGGER.info("EV charge-onset time (fan-out) set to %r", v)

    def set_ev_battery_drain_soc(self, value: int) -> None:
        """Update EV battery-drain pause threshold at runtime (v4.3.3).

        Slider write goes through here; takes effect on next decision tick.
        Used by determine_battery_drain_actions to gate EV pause.
        """
        self._ev_battery_drain_soc = int(value)
        _LOGGER.info("EV battery drain SOC threshold set to %d%%", int(value))
        # EC-SOC-LADDER-XVALIDATE-1: re-check after live slider write.
        self._check_threshold_ladder()

    @property
    def fill_priority_soc(self) -> int:
        """Current EV fill-priority pause threshold (v4.7.6 D2).

        When SOC < this AND solar forecast remaining >= excess_solar_kwh,
        URA pauses EVSEs/L1 plugs so the home battery fills first.
        """
        return self._fill_priority_soc

    def set_fill_priority_soc(self, value: int) -> None:
        """Update EV fill-priority pause threshold at runtime (v4.7.6 D3.2).

        Slider write goes through here; takes effect on next decision tick.
        """
        self._fill_priority_soc = int(value)
        _LOGGER.info("EV fill-priority SOC threshold set to %d%%", int(value))
        # EC-SOC-LADDER-XVALIDATE-1: re-check after live slider write.
        self._check_threshold_ladder()

    @property
    def excess_solar_soc(self) -> int:
        """Current EV excess-solar turn-ON SOC threshold (v4.7.6.1 D1).

        When home battery SOC >= this AND solar surplus is available, URA
        turns EVSEs/L1 plugs ON even during off-peak pause so the surplus
        is consumed rather than exported.
        """
        return self._excess_solar_soc

    def set_excess_solar_soc(self, value: int) -> None:
        """Update EV excess-solar turn-ON SOC threshold at runtime (v4.7.6.1 D1).

        Slider write goes through here; takes effect on next decision tick
        via the tick-snapshot in _async_evaluate_dynamic_presets (Bug Class
        #14 mitigation — mirrors the v4.7.6 B-M3 fix for fill_priority_soc).
        """
        self._excess_solar_soc = int(value)
        _LOGGER.info("EV excess-solar SOC threshold set to %d%%", int(value))
        # EC-SOC-LADDER-XVALIDATE-1: re-check after live slider write.
        self._check_threshold_ladder()

    # ------------------------------------------------------------------
    # EVSE Drain-Precedence setters (Session B1) — knob entity → coord
    # ------------------------------------------------------------------
    # Called by the Switch / Number / Select entities BEFORE their
    # `async_update_entry` writeback, so the next decision tick reads
    # the fresh value even if the CM options-update listener is still in
    # flight. Runtime readers (wired by Session B2) will read these attrs
    # via `is_dp_enabled()` etc.
    @property
    def dp_enabled(self) -> bool:
        return self._dp_enabled

    def set_dp_enabled(self, value: bool) -> None:
        self._dp_enabled = bool(value)
        _LOGGER.info("Drain-precedence enabled=%s", bool(value))

    @property
    def dp_eval_delay_min(self) -> int:
        return self._dp_eval_delay_min

    def set_dp_eval_delay_min(self, value: int) -> None:
        self._dp_eval_delay_min = int(value)
        _LOGGER.info("Drain-precedence eval delay set to %d min", int(value))

    @property
    def dp_margin_min(self) -> int:
        return self._dp_margin_min

    def set_dp_margin_min(self, value: int) -> None:
        self._dp_margin_min = int(value)
        _LOGGER.info("Drain-precedence margin set to %d min", int(value))

    @property
    def dp_must_start_by_min(self) -> int:
        return self._dp_must_start_by_min

    def set_dp_must_start_by_min(self, value: int) -> None:
        self._dp_must_start_by_min = int(value)
        _LOGGER.info(
            "Drain-precedence must-start-by set to %d min past midnight",
            int(value),
        )

    @property
    def dp_needed_kwh_garage_a(self) -> float:
        return self._dp_needed_kwh_garage_a

    def set_dp_needed_kwh_garage_a(self, value: float) -> None:
        self._dp_needed_kwh_garage_a = float(value)
        _LOGGER.info(
            "Drain-precedence needed_kwh (garage A) set to %.2f kWh", float(value)
        )

    @property
    def dp_needed_kwh_garage_b(self) -> float:
        return self._dp_needed_kwh_garage_b

    def set_dp_needed_kwh_garage_b(self, value: float) -> None:
        self._dp_needed_kwh_garage_b = float(value)
        _LOGGER.info(
            "Drain-precedence needed_kwh (garage B) set to %.2f kWh", float(value)
        )

    @property
    def dp_house_load_source(self) -> str:
        return self._dp_house_load_source

    def set_dp_house_load_source(self, value: str) -> None:
        from .energy_const import (
            DP_HOUSE_LOAD_SOURCES,
            CONF_DP_HOUSE_LOAD_SOURCE as _DEFAULT,
        )
        v = str(value)
        if v not in DP_HOUSE_LOAD_SOURCES:
            _LOGGER.warning(
                "Drain-precedence house_load_source %r not in %s — coerced to %s",
                v, list(DP_HOUSE_LOAD_SOURCES), _DEFAULT,
            )
            v = _DEFAULT
        self._dp_house_load_source = v
        _LOGGER.info("Drain-precedence house_load_source set to %s", v)

    # ------------------------------------------------------------------
    # v5.21.0 fix-up (SECOND OPERATOR ADDITION 2026-07-17) — D2 detection
    # knobs (rung-2 setters). All three preserve kill-switch semantics
    # documented in energy_const.py:344-347 (threshold 0 = detection off;
    # lag 0 = alert off, attribute still populated).
    # ------------------------------------------------------------------
    @property
    def soc_divergence_threshold_pp(self) -> int:
        return getattr(self._battery, "_soc_divergence_threshold_pp", 0)

    def set_soc_divergence_threshold_pp(self, value: int) -> None:
        v = max(0, int(value))
        self._battery._soc_divergence_threshold_pp = v
        _LOGGER.info(
            "D2 SOC-divergence threshold set to %d pp (0 = detection off)", v,
        )

    @property
    def soc_divergence_dwell_min(self) -> int:
        return getattr(self._battery, "_soc_divergence_dwell_min", 0)

    @property
    def bill_cycle_day(self) -> int:
        return self._billing._bill_cycle_day

    def set_bill_cycle_day(self, value: int) -> None:
        """EC-BILL-CYCLE-DAY-WIRED-1: apply a cycle-day change in place.

        Both trackers re-key without wiping the running cycle; the cost
        totals (and outage-day count) are then re-seeded from the DB for the
        new window by a tracked background task.
        """
        from homeassistant.util import dt as _dt
        from .energy_const import clamp_bill_cycle_day
        day = clamp_bill_cycle_day(value)
        now = _dt.now()
        changed = self._billing.set_bill_cycle_day(day, now)
        self._peak_avoidance.set_bill_cycle_day(day, now)
        _LOGGER.info("Billing cycle day set to %d (changed=%s)", day, changed)
        if changed:
            # Fix-up A#1: the utility cache describes the old cycle window;
            # drop it and let the next decision cycle refresh at once.
            self._utility_stats_cache = None
            self._utility_stats_last_run = None
            # Review B B1: a superseded reseed must not finish last and write
            # the old window's totals.
            _prev = self._bill_cycle_reseed_task
            if _prev is not None and not _prev.done():
                _prev.cancel()
            self._bill_cycle_reseed_task = self.hass.async_create_task(
                self._reseed_cycle_after_day_change(now)
            )

    async def _reseed_cycle_after_day_change(self, now) -> None:
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        try:
            cycle_start = self._billing._get_cycle_start(now).isoformat()
            data = await db.get_energy_daily_for_cycle(
                cycle_start, now.date().isoformat()
            )
            self._billing.reseed_cycle(data)
        except Exception as e:  # noqa: BLE001
            _LOGGER.warning("Billing cycle re-seed after day change failed: %s", e)
        await self._refresh_outage_days_this_cycle()

    def set_soc_divergence_dwell_min(self, value: int) -> None:
        v = max(0, int(value))
        self._battery._soc_divergence_dwell_min = v
        _LOGGER.info("D2 SOC-divergence dwell set to %d min", v)

    @property
    def cloud_lag_alert_s(self) -> int:
        return getattr(self._battery, "_cloud_lag_alert_s", 0)

    def set_cloud_lag_alert_s(self, value: int) -> None:
        v = max(0, int(value))
        self._battery._cloud_lag_alert_s = v
        _LOGGER.info(
            "D2 cloud settings-lag alert set to %ds (0 = alert off, attr still populated)",
            v,
        )

    async def _check_fill_priority_nm_trip(
        self,
        fill_priority_soc_tick: int | None = None,
    ) -> None:
        """v4.7.6 D4: Fire NM trip once per day on first fill-priority pause.

        Edge detection: tracks previous-tick `_paused_by_fill_priority` empty
        state. Trips LOW NM alert when transitioning empty → non-empty AND the
        trip hasn't fired today.

        Gated by observation mode (Bug Class #23 — gate at dispatch, not in
        handler) because `_send_nm_alert` does not gate observation_mode.

        v4.7.6 fix-up B-M3: `fill_priority_soc_tick` is the tick-snapshot
        captured at the top of `_async_decision_cycle`. Used in the NM
        message body so the threshold reported matches what the rule used
        even if `set_fill_priority_soc` ran mid-tick. Falls back to the
        live attr when omitted (test paths only).
        """
        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 Table A: battery-only page; no battery
            # configured → nothing to report.
            return
        # v4.7.6 fix-up B-H4: include L1 plug fill-priority set in the
        # currently_paused union so the NM trip fires on L1-only pauses
        # (D4 L1 plug parity). Previously only EVPool's set was checked.
        currently_paused = bool(
            self._ev._paused_by_fill_priority
            or self._smart_plugs._paused_by_fill_priority
        )
        if not currently_paused:
            # Reset edge-detection state when nothing is paused this tick.
            self._fill_priority_was_empty = True
            return

        if not self._fill_priority_was_empty:
            return  # Already paused last tick — no rising edge.

        # v4.7.6 fix-up B-M4: defer the rising-edge consumption until AFTER
        # the observation-mode gate so an observation-mode-suppressed tick
        # doesn't burn the day's edge token silently.
        if self._observation_mode:
            _LOGGER.debug(
                "Fill-priority rising edge in observation mode — NM trip suppressed"
            )
            return

        # Past the obs-mode gate — consume the rising edge.
        self._fill_priority_was_empty = False

        from homeassistant.util import dt as dt_util
        today_iso = dt_util.now().date().isoformat()
        if self._fill_priority_nm_trip_date == today_iso:
            return  # Already tripped today.

        self._fill_priority_nm_trip_date = today_iso
        soc = self._battery.battery_soc
        remaining = self._battery.solcast_remaining
        try:
            # v4.7.6 fix-up B-M3: prefer tick-snapshot threshold for the
            # message body. Falls back to live attr if caller didn't pass.
            # EC-SOC-LADDER-XVALIDATE-1 D2: caller-supplied tick snapshot
            # is preferred (already routed through the safe accessor at
            # the top of the actuation block). Fallback path also reads
            # through the accessor so a message emitted outside a tick
            # cannot leak an inverted raw attr.
            if fill_priority_soc_tick is not None:
                target_soc_for_msg = int(fill_priority_soc_tick)
            else:
                # LOW fix (B-LOW): guard the display-surface accessor
                # call — a malformed ladder must not take down the NM
                # message. Fall back to the raw attr if the accessor
                # raises for any reason.
                try:
                    _fp_safe = (
                        self.safely_ordered_ladder().get("fill_priority_soc")
                    )
                except Exception:  # noqa: BLE001
                    _fp_safe = None
                target_soc_for_msg = (
                    int(_fp_safe)
                    if _fp_safe is not None
                    else int(self._fill_priority_soc)
                )
            await self._send_nm_alert(
                title="EVSE Paused for Battery Fill",
                message=(
                    f"EVSE paused for battery fill "
                    f"(SOC {soc:.0f}%, target {target_soc_for_msg}%, "
                    f"solar forecast {remaining:.1f} kWh remaining)"
                    if soc is not None and remaining is not None
                    else "EVSE paused for battery fill (fill-priority active)"
                ),
                severity="low",
                hazard_type="evse_fill_priority",
                location="energy",
            )
            _LOGGER.info(
                "Fill-priority NM trip fired (date=%s, ev_paused=%s, plug_paused=%s)",
                today_iso,
                list(self._ev._paused_by_fill_priority),
                list(self._smart_plugs._paused_by_fill_priority),
            )
        except Exception:
            _LOGGER.warning(
                "Fill-priority NM trip dispatch failed (non-fatal)", exc_info=True
            )

    @property
    def tou_period(self) -> str:
        """Current TOU period."""
        return self._tou.get_current_period()

    @property
    def tou_rate(self) -> float:
        """Current TOU import rate."""
        return self._tou.get_current_rate()

    @property
    def tou_season(self) -> str:
        """Current TOU season."""
        return self._tou.get_season()

    @property
    def battery_status(self) -> dict[str, Any]:
        """Current battery strategy status."""
        return self._battery.get_status()

    @property
    def solar_day_class(self) -> str:
        """Current solar day classification."""
        return self._battery.classify_solar_day()

    @property
    def last_battery_decision(self) -> dict[str, Any]:
        """Last battery decision details."""
        return self._last_battery_decision

    # E2 accessors
    @property
    def pool_optimizer(self) -> PoolOptimizer:
        """Return the pool optimizer."""
        return self._pool

    @property
    def ev_controller(self) -> EVChargerController:
        """Return the EV charger controller."""
        return self._ev

    @property
    def pool_status(self) -> dict[str, Any]:
        """Current pool optimization status."""
        return self._pool.get_status()

    @property
    def ev_status(self) -> dict[str, Any]:
        """Current EV charging status.

        v4.7.6 D4 + D6.3: threads the configured fill-priority target SOC
        and bridges in the SmartPlugController status so L1 plugs appear
        as peer entries with the same 6-key shape as EVSEs.
        """
        # EC-SOC-LADDER-XVALIDATE-1 D2: read fill-priority through the safe
        # accessor once per call so status surfaces cannot render an
        # inverted band. Fall back to the raw attr if the accessor
        # returned None OR raised (LOW fix B-LOW: display-surface must
        # not depend on a healthy ladder).
        try:
            _fp_safe = self.safely_ordered_ladder().get("fill_priority_soc")
        except Exception:  # noqa: BLE001
            _fp_safe = None
        _fp_status = (
            int(_fp_safe) if _fp_safe is not None else self._fill_priority_soc
        )
        try:
            # v4.7.6 fix-up C-H1 / A-L3: thread the configured target SOC
            # into the plug surface so its `pause_reason_human` renders the
            # peer-shaped target string (matches EV format).
            plug_status = self._smart_plugs.get_status(
                fill_priority_target_soc=_fp_status,
            )
        except Exception:  # pragma: no cover — defensive
            plug_status = {}
        status = self._ev.get_status(
            fill_priority_target_soc=_fp_status,
            plug_status=plug_status,
        )
        # SolarFollowController D1 §6 — merge modulation attrs (read-only,
        # no DP or peer state consulted; derived solely from D1's own state).
        try:
            if self._solar_follow is not None:
                status.update(self._solar_follow.get_status())
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "solar-follow get_status raised (swallowed)", exc_info=True,
            )
        return status

    # E3 accessors
    @property
    def circuit_status(self) -> dict[str, Any]:
        """Current circuit monitor status."""
        return self._circuits.get_status()

    @property
    def generator_status(self) -> dict[str, Any]:
        """Current generator status."""
        return self._generator.get_status()

    # E4 accessors
    @property
    def billing_status(self) -> dict[str, Any]:
        """Current billing status."""
        return self._billing.get_status()

    @property
    def cost_today(self) -> float:
        """Net cost today."""
        return self._billing.cost_today

    @property
    def cost_this_cycle(self) -> float:
        """Net cost so far in billing cycle."""
        return self._billing.cost_this_cycle

    @property
    def predicted_bill(self) -> float | None:
        """Predicted monthly bill."""
        return self._billing.predicted_bill

    # =========================================================================
    # EC-BILL-UTILITY-DIVERGENCE-FROM-STATS-1 — utility hourly statistics
    # (PLANNING_ec_bill_divergence_from_smarthub_stats.md, Rev 2 binding)
    # =========================================================================

    def _maybe_schedule_utility_refresh(self, now=None) -> None:
        """Schedule (never await) the utility-statistics refresh.

        Gates: import id configured (blank = kill switch), no refresh in
        flight (single-flight), and ``UTILITY_STATS_REFRESH_MIN`` elapsed
        since the last run (first tick runs: stamp starts None). The stamp
        and the in-flight flag are set BEFORE the task starts so a raising
        query does not retry every tick and an overlapping decision cycle
        cannot start a second query. The task handle is retained so teardown
        cancels it (same slot idiom as ``_dp_eval_last_task``).
        """
        # B-L3 fix-up: never schedule once EC is disabled or teardown has
        # started (a decision cycle finishing during/after teardown would
        # otherwise start a recorder query against a torn-down EC).
        if not getattr(self, "_enabled", True):
            return
        if getattr(self, "_utility_stats_closed", False):
            return
        # B-M1 fix-up: ids are read LIVE from the CM options every call, so
        # an options save applies without any reload.
        imp_id, exp_id = self._utility_stat_ids()
        # EC-BILL-PREDICTION-FORECAST-1: every decision cycle hands the bill
        # predictor the live config + cache (before the kill-switch return,
        # so blanking the id switches the predictor off the utility path).
        self._push_bill_forecast_inputs()
        if not imp_id:
            return
        if self._utility_stats_inflight:
            return
        from datetime import timedelta as _td  # noqa: PLC0415
        from homeassistant.util import dt as _dt_util  # noqa: PLC0415
        from .energy_const import UTILITY_STATS_REFRESH_MIN  # noqa: PLC0415

        if now is None:
            now = _dt_util.now()
        last = self._utility_stats_last_run
        prev_ids = getattr(self, "_utility_stats_ids_used", None)
        ids_changed = prev_ids is not None and (imp_id, exp_id) != prev_ids
        if ids_changed:
            # New ids: the cached comparison describes the old series; drop
            # it and refresh now rather than after the interval.
            self._utility_stats_cache = None
        elif last is not None and (now - last) < _td(minutes=UTILITY_STATS_REFRESH_MIN):
            return
        self._utility_stats_ids_used = (imp_id, exp_id)
        self._utility_stats_inflight = True
        self._utility_stats_last_run = now
        coro = self._async_refresh_utility_stats(now)
        try:
            _create_bg = getattr(self.hass, "async_create_background_task", None)
            if _create_bg is not None:
                task = _create_bg(coro, "ura_ec_utility_stats_refresh")
            else:
                task = self.hass.async_create_task(coro)
        except Exception:  # noqa: BLE001
            coro.close()
            self._utility_stats_inflight = False
            raise
        self._utility_stats_task = task

    def _utility_stat_ids(self) -> tuple[str, str]:
        """(import_id, export_id) read LIVE from the merged CM options.

        B-M1 fix-up: REUSES ``_get_cm_options`` (re-read every call). Falls
        back to the construction-time values only when no CM entry is
        readable (boot path / test stubs).
        """
        from .energy_const import (  # noqa: PLC0415
            CONF_ENERGY_UTILITY_EXPORT_STATISTIC_ID,
            CONF_ENERGY_UTILITY_IMPORT_STATISTIC_ID,
        )
        opts: dict = {}
        getter = getattr(self, "_get_cm_options", None)
        if getter is not None:
            try:
                opts = getter() or {}
            except Exception:  # noqa: BLE001
                opts = {}
        if not isinstance(opts, dict) or not opts:
            return (
                str(getattr(self, "_utility_import_stat_id", "") or "").strip(),
                str(getattr(self, "_utility_export_stat_id", "") or "").strip(),
            )
        return (
            str(opts.get(CONF_ENERGY_UTILITY_IMPORT_STATISTIC_ID) or "").strip(),
            str(opts.get(CONF_ENERGY_UTILITY_EXPORT_STATISTIC_ID) or "").strip(),
        )

    def _cancel_utility_refresh(self) -> None:
        """Cancel an in-flight utility refresh task (teardown)."""
        # EC-COST-AND-FORECAST-MATH-1 D9: forecast-inputs refresh task.
        for _slot in ("_forecast_inputs_task", "_forecast_tick_task"):
            _fi = getattr(self, _slot, None)
            if _fi is not None and not _fi.done():
                _fi.cancel()
            setattr(self, _slot, None)
        try:
            task = getattr(self, "_utility_stats_task", None)
            if task is not None and not task.done():
                task.cancel()
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "utility stats task cancel raised (swallowed)", exc_info=True,
            )
        self._utility_stats_task = None
        # EC-BILL-CYCLE-DAY-WIRED-1: one-shot re-seed task (same teardown).
        _reseed = getattr(self, "_bill_cycle_reseed_task", None)
        if _reseed is not None and not _reseed.done():
            _reseed.cancel()
        self._bill_cycle_reseed_task = None

    async def _query_utility_statistics(self, start_utc, statistic_ids: set[str]):
        """Hourly ``change`` rows for ``statistic_ids`` since ``start_utc``.

        Runs ``statistics_during_period`` (sync, opens a recorder session) on
        the RECORDER executor, the hvac_override.py pattern. Lazy imports:
        ``recorder`` is not a manifest dependency (boot-incident memory);
        the caller checks it is loaded.
        """
        from homeassistant.components.recorder import (  # noqa: PLC0415
            get_instance as _recorder_get_instance,
        )
        from homeassistant.components.recorder.statistics import (  # noqa: PLC0415
            statistics_during_period,
        )

        return await _recorder_get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass, start_utc, None, set(statistic_ids), "hour", None,
            {"change"},
        )

    async def _async_refresh_utility_stats(self, now) -> None:
        """Background body: query, price, compare, cache. Clears in-flight."""
        try:
            components = getattr(getattr(self.hass, "config", None), "components", ())
            if "recorder" not in components:
                return
            from datetime import (  # noqa: PLC0415
                datetime as _dt, time as _time, timedelta as _td, timezone as _tz,
            )
            from homeassistant.util import dt as _dt_util  # noqa: PLC0415
            from .energy_billing import price_hourly_utility_rows  # noqa: PLC0415

            tz = now.tzinfo or _dt_util.get_default_time_zone()
            cycle_start = self._billing._get_cycle_start(now)
            # Rev 2 M1: previous cycle start via the SAME helper, never
            # hand-rolled month arithmetic.
            prev_cycle_start = self._billing._get_cycle_start(
                _dt.combine(cycle_start - _td(days=1), _time(12), tzinfo=tz)
            )
            start_local = _dt.combine(prev_cycle_start, _time(0), tzinfo=tz)
            start_utc = start_local.astimezone(_tz.utc)
            imp_id, exp_id = getattr(
                self, "_utility_stats_ids_used", None,
            ) or self._utility_stat_ids()
            ids = {imp_id} | ({exp_id} if exp_id else set())
            result = await self._query_utility_statistics(start_utc, ids) or {}
            priced = price_hourly_utility_rows(
                result.get(imp_id) or [],
                (result.get(exp_id) or []) if exp_id else [],
                self._tou, tz,
            )
            newest = None
            for row in result.get(imp_id) or []:
                st = row.get("start")
                if isinstance(st, (int, float)) and (newest is None or st > newest):
                    newest = st
            self._utility_stats_cache = await self._compute_utility_comparison(
                priced, now, cycle_start, prev_cycle_start, newest, tz,
                export_configured=bool(exp_id),
            )
            self._utility_stats_error = None
            self._utility_stats_refreshed_at = now.isoformat()
            await self._bill_forecast_after_refresh(now)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001
            # Keep the cached result; surface the error as an attribute.
            self._utility_stats_error = f"{type(err).__name__}: {err}"
            _LOGGER.debug("utility statistics refresh failed", exc_info=True)
        finally:
            self._utility_stats_inflight = False

    async def _compute_utility_comparison(
        self, priced, now, cycle_start, prev_cycle_start, newest_ts, tz,
        export_configured: bool | None = None,
    ) -> dict[str, Any]:
        """Same-window comparison against EC's ``energy_daily`` (INV-1).

        Both sides are sums over the IDENTICAL local-date window. An empty
        window publishes no block (never 0 / 100).
        """
        from datetime import datetime as _dt, timedelta as _td  # noqa: PLC0415
        from .energy_billing import (  # noqa: PLC0415
            build_utility_divergence_block,
            daily_net_from_priced,
            service_charge,
            sum_utility_window,
            tou_import_rate_floor,
            utility_window_end,
        )
        from .energy_const import (  # noqa: PLC0415
            UTILITY_RATE_FLOOR_REL_TOL,
            UTILITY_STATS_STALE_H,
        )

        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if export_configured is None:
            export_configured = bool(self._utility_stat_ids()[1])
        today = now.date()
        window_end = utility_window_end(priced)

        # Per-day reads stay as-is: a grouped query needs a new database.py
        # DAO (Tier 2-DB trigger); hourly cadence x ~60 days is acceptable.
        async def _ec_side(start, end):
            if db is None:
                return {"days": 0}, None
            ec = await db.get_energy_daily_for_cycle(start.isoformat(), end.isoformat())
            underpriced = 0
            d = start
            while d < end:
                row = await db.get_energy_daily_for_cycle(
                    d.isoformat(), (d + _td(days=1)).isoformat(),
                )
                kwh = float(row.get("import_kwh") or 0.0)
                if row.get("days") and kwh > 0:
                    rate = float(row.get("import_cost") or 0.0) / kwh
                    floor = tou_import_rate_floor(self._tou, d, tz)
                    if rate < floor * (1.0 - UTILITY_RATE_FLOOR_REL_TOL):
                        underpriced += 1
                d += _td(days=1)
            return ec, underpriced

        out: dict[str, Any] = {"current": None, "last_cycle": None}
        if window_end is not None:
            cur_end = min(window_end, today)
            if cur_end > cycle_start:
                util = sum_utility_window(priced, cycle_start, cur_end)
                ec, under = await _ec_side(cycle_start, cur_end)
                out["current"] = build_utility_divergence_block(
                    cycle_start, cur_end, util, ec, under, export_configured,
                )
            if window_end >= cycle_start:
                util = sum_utility_window(priced, prev_cycle_start, cycle_start)
                ec, under = await _ec_side(prev_cycle_start, cycle_start)
                last = build_utility_divergence_block(
                    prev_cycle_start, cycle_start, util, ec, under,
                    export_configured,
                )
                # A-M2 fix-up: service charge from the LOADED rate file
                # (TOURateEngine.service_availability_monthly); the PEC
                # constant only when the engine cannot supply a number.
                # Single producer shared with the bill predictor.
                last["utility_bill_estimate"] = round(
                    last["utility_net_cost"] + service_charge(self._tou), 2,
                )
                out["last_cycle"] = last
        # EC-BILL-PREDICTION-FORECAST-1: the predictor's inputs (window end
        # and per-day net $ of the covered dates) from the SAME priced series.
        out["window_end"] = window_end.isoformat() if window_end else None
        out["daily_net"] = daily_net_from_priced(priced, window_end)
        if newest_ts is not None:
            newest = _dt.fromtimestamp(float(newest_ts), tz)
            age_h = (now - newest).total_seconds() / 3600.0
            out["newest_hour"] = newest.isoformat()
            out["data_age_h"] = round(age_h, 1)
            out["stale"] = age_h > UTILITY_STATS_STALE_H
        else:
            out["newest_hour"] = None
            out["data_age_h"] = None
            out["stale"] = True
        return out

    def _current_utility_cache(self) -> dict[str, Any]:
        """The utility cache if it describes the CURRENT ids, else {}.

        B-M1: ids changed since the cached run; never publish (or predict
        from) the old series' comparison under the new ids.
        """
        cache = self._utility_stats_cache or {}
        if getattr(self, "_utility_stats_ids_used", None) not in (
            None, self._utility_stat_ids(),
        ):
            cache = {}
        return cache

    def _push_bill_forecast_inputs(self) -> None:
        """Hand the bill predictor its utility inputs (configured + cache)."""
        setter = getattr(self._billing, "set_utility_forecast_inputs", None)
        if setter is None:
            return
        configured = bool(self._utility_stat_ids()[0])
        setter(configured, self._current_utility_cache() or None)

    async def _bill_forecast_after_refresh(self, now) -> None:
        """After a utility refresh: re-predict, snapshot/score the ledger,
        persist when the ledger changed (one write per day + one at close).
        """
        self._push_bill_forecast_inputs()
        refresh = getattr(self._billing, "refresh_prediction", None)
        if refresh is None:
            return
        refresh(now)
        if not getattr(self, "_bill_ledger_ready", False):
            # Fix-up B (MEDIUM): the setup restore can time out before the
            # ledger step. Retry it lazily; ready is set only on a successful
            # load, so a persisted ledger is never overwritten by an empty one.
            if not await self._load_bill_forecast_ledger():
                return
        cache = self._current_utility_cache()
        if not self._billing.ledger_tick(now, cache.get("last_cycle")):
            return
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return
        from .energy_const import BILL_FORECAST_LEDGER_KEY  # noqa: PLC0415
        await db.save_energy_state(
            BILL_FORECAST_LEDGER_KEY, self._billing.ledger.to_json(),
        )

    async def _load_bill_forecast_ledger(self) -> bool:
        """Load the persisted ledger; True (and ready) only on a successful read.

        A missing row is a successful read (fresh ledger). No DB or a read
        error leaves ready False so nothing is written over the stored ledger.
        """
        from .energy_const import BILL_FORECAST_LEDGER_KEY  # noqa: PLC0415
        db = self.hass.data.get("universal_room_automation", {}).get("database")
        if db is None:
            return False
        try:
            raw = await db.restore_energy_state(BILL_FORECAST_LEDGER_KEY)
        except Exception as e:  # noqa: BLE001
            _LOGGER.warning("Could not restore bill forecast ledger: %s", e)
            return False
        self._billing.ledger.load_json(raw)
        self._bill_ledger_ready = True
        return True

    async def _restore_bill_forecast_ledger(self) -> None:
        """Setup restore step; a failure is retried lazily after a refresh."""
        await self._load_bill_forecast_ledger()

    def _utility_statistics_divergence(self) -> dict[str, Any]:
        """D3 publish shape (legacy keys kept, like-for-like values)."""
        cache = self._current_utility_cache()
        cur = cache.get("current") or None
        return {
            "utility_source": "statistics",
            # Legacy keys: current-window utility import / EC billed import
            # (``envoy_kwh`` name kept for the dashboard) / kWh divergence %.
            "utility_kwh": cur.get("utility_import_kwh") if cur else None,
            "envoy_kwh": cur.get("ec_import_kwh") if cur else None,
            "divergence_pct": cur.get("divergence_kwh_pct") if cur else None,
            "utility_cost": cur.get("utility_net_cost") if cur else None,
            "ec_cost": cur.get("ec_net_cost") if cur else None,
            "divergence_cost": cur.get("divergence_cost") if cur else None,
            "divergence_cost_pct": cur.get("divergence_cost_pct") if cur else None,
            "window": (
                f"{cur['window_start']}..{cur['window_end']}" if cur else None
            ),
            "current": cur,
            "data_age_h": cache.get("data_age_h"),
            "stale": cache.get("stale"),
            "last_cycle": cache.get("last_cycle"),
            "refreshed_at": self._utility_stats_refreshed_at,
            "error": self._utility_stats_error,
        }

    @property
    def utility_meter_divergence(self) -> dict[str, Any] | None:
        """Compare utility meter reading against Envoy-derived cycle import.

        Returns dict with divergence info, or None if utility meter not configured.

        Note: The utility meter (SmartHub) resets on its own cycle (typically
        the 1st of the month). URA's billing cycle resets on bill_cycle_day
        (configurable, default 9th). The divergence is only meaningful when
        both cycles started at the same time. The `cycles_aligned` flag
        indicates whether the comparison is valid.

        EC-BILL-UTILITY-DIVERGENCE-FROM-STATS-1 D3: when the utility import
        statistic id is configured, the same-window statistics comparison is
        the SOLE publisher (precedence: statistics win; the entity branch
        below does not run). Blank ids = this branch is skipped and the
        legacy entity branch runs byte-identically.
        """
        if self._utility_stat_ids()[0]:
            return self._utility_statistics_divergence()
        if not self._utility_meter_entity:
            return None
        state = self.hass.states.get(self._utility_meter_entity)
        if not state or state.state in ("unknown", "unavailable"):
            return None
        try:
            utility_kwh = float(state.state)
        except (ValueError, TypeError):
            return None
        envoy_kwh = self._billing.import_kwh_cycle

        # Check cycle alignment: utility last_reset vs URA cycle start
        cycles_aligned = False
        utility_reset = state.attributes.get("last_reset")
        billing_status = self._billing.get_status()
        ura_cycle_start = billing_status.get("cycle_start_date") if billing_status else None
        if utility_reset and ura_cycle_start:
            # Compare dates (ignore time)
            try:
                from homeassistant.util import dt as dt_util
                u_dt = dt_util.parse_datetime(str(utility_reset))
                u_date = u_dt.date() if u_dt else None
                # ura_cycle_start is typically "YYYY-MM-DD" string
                from datetime import date as _date_cls
                if isinstance(ura_cycle_start, str) and len(ura_cycle_start) >= 10:
                    c_date = _date_cls.fromisoformat(ura_cycle_start[:10])
                else:
                    c_date = None
                if u_date and c_date:
                    cycles_aligned = abs((u_date - c_date).days) <= 2
            except Exception:
                pass

        ref = max(utility_kwh, envoy_kwh, 1.0)
        divergence_pct = abs(utility_kwh - envoy_kwh) / ref * 100
        return {
            "utility_kwh": round(utility_kwh, 2),
            "envoy_kwh": round(envoy_kwh, 2),
            "divergence_pct": round(divergence_pct, 1),
            "cycles_aligned": cycles_aligned,
            "utility_entity": self._utility_meter_entity,
        }

    @property
    def current_effective_rate(self) -> float:
        """Current effective import rate."""
        return self._billing.current_effective_rate

    def get_billing_cycle_start(self, now=None):
        """Public accessor for the current billing cycle's start date.

        Thin, exception-guarded wrapper over
        `CostTracker._get_cycle_start(now)` so cross-coordinator callers
        (e.g. HVAC override AC-ramp savings) do not need to reach into
        the private `_billing` attribute (Bug Class #55: private
        cross-coordinator reach).

        Returns `date | None` — `None` if billing hasn't been constructed
        or the underlying helper raises.
        """
        try:
            if self._billing is None:
                return None
            if now is None:
                from homeassistant.util import dt as _dt_util
                now = _dt_util.now()
            return self._billing._get_cycle_start(now)
        except Exception as e:  # noqa: BLE001
            _LOGGER.debug(
                "get_billing_cycle_start: fallback path taken (%s)", e,
            )
            return None

    # E5 accessors
    @property
    def forecast_today(self) -> dict[str, Any]:
        """Today's energy forecast."""
        return self._predictor._get_current_prediction()

    @property
    def battery_full_time(self) -> str | None:
        """Estimated time battery reaches 100%.

        Live SOC takes priority, then predictor cache, then hold cache.
        The hold cache retains the last known value through Envoy outages.
        """
        soc = self._battery.battery_soc
        if soc is not None and soc >= 99:
            self._last_battery_full_time = "already_full"
            return "already_full"
        result = self._predictor._battery_full_time
        if result is not None:
            self._last_battery_full_time = result
            return result
        # Envoy offline + predictor stale — return last known value
        return self._last_battery_full_time

    @property
    def battery_full_time_attrs(self) -> dict:
        """H2 diagnostic attrs for the Battery Full Time sensor.

        v5.16.1 fix-up follow-up (Bug Class #55): the predictor computed
        these (basis, current_charge_rate_kw, taper_band, taper_note,
        missing_input, ...) but no entity surfaced them — the sensor had
        no extra_state_attributes at all.
        """
        return dict(getattr(self._predictor, "_battery_full_time_attrs", {}) or {})

    @property
    def forecast_accuracy(self) -> float:
        """Rolling forecast accuracy percentage."""
        return self._accuracy.rolling_accuracy

    @property
    def predicted_import_kwh(self) -> float | None:
        """Predicted grid import today (kWh, >= 0).

        EC-COST-AND-FORECAST-MATH-1 D7: ``max(consumption − production, 0)``.
        No usable-battery subtraction: over a whole day the battery cannot
        cancel a deficit unless SOC ends lower, and the solar that refills
        it is already counted in production. Reads the CONSUMED
        ``predicted_consumption_kwh`` unchanged (INV-SHADOW-1). The plan's
        bias term (trailing import−export vs consumption−solar) is a Build-2
        (D3) producer and is not applied here yet.
        """
        forecast = self._predictor._get_current_prediction()
        consumption = forecast.get("predicted_consumption_kwh")
        production = forecast.get("predicted_production_kwh")
        if consumption is None or production is None:
            return None
        return round(max(float(consumption) - float(production), 0.0), 1)

    @property
    def predicted_consumption_kwh(self) -> float | None:
        """Predicted total home consumption today (kWh)."""
        return self._predictor._get_current_prediction().get("predicted_consumption_kwh")

    # E6 accessors
    @property
    def energy_situation(self) -> str:
        """Overall energy situation."""
        return self._energy_situation

    @property
    def hvac_constraint(self) -> dict[str, Any]:
        """Current HVAC constraint — full detail for sensors.

        A-LOW #53: This property intentionally duplicates 9 fields with
        `_build_energy_constraint()` rather than routing through it,
        because `max_runtime` here is recomputed LIVE from the current
        `_tou.get_next_transition()` (a display value that must not go
        stale between constraint updates), whereas the builder uses the
        stashed `_hvac_constraint_max_runtime` frozen at last dispatch.
        Two sites, different semantics — do not consolidate blindly.
        """
        transition = self._tou.get_next_transition()
        max_runtime = None
        if self._hvac_constraint_mode in ("coast", "shed"):
            max_runtime = int(transition.get("hours_until", 0) * 60)

        soc = self._battery.battery_soc or 0
        solar_class = self._battery.classify_solar_day()

        return {
            "mode": self._hvac_constraint_mode,
            "offset": self._hvac_constraint_offset,
            "max_runtime_minutes": max_runtime,
            "reason": self._hvac_constraint_reason,
            "solar_class": solar_class,
            "soc": soc if soc > 0 else None,
            "forecast_high_temp": self._cached_forecast_high,
            "forecast_low_temp": self._cached_forecast_low,
            "fan_assist": self._hvac_constraint_mode in ("coast", "shed"),
        }

    # boot-decoupling C7 fix: dynamic registration of sub-switches for
    # restore accounting. Each switch (factory and HVACDynamicPresetSwitch)
    # calls this at construction so the pending counter reflects the actual
    # population — no hardcoded 6.
    def register_sub_switch_for_restore_accounting(
        self, unique_suffix: str,
    ) -> None:
        """Register a sub-switch for deferred-restore convergence tracking.

        Idempotent — repeat registrations (e.g. on reload) are no-ops.
        """
        if unique_suffix in self._registered_sub_switches:
            return
        self._registered_sub_switches.add(unique_suffix)
        self._pending_sub_switch_restores += 1
        _LOGGER.debug(
            "EC sub-switch registered for restore accounting: %s "
            "(pending=%d)",
            unique_suffix, self._pending_sub_switch_restores,
        )

    # v4.7.x D2 fix-up H1: sub-switch restore completion tracking
    def notify_sub_switch_restore_complete(self) -> None:
        """Called by each EC sub-switch when its deferred restore completes.

        Decrements the pending-restore counter.  The counter floor is 0 —
        redundant calls (e.g. if a switch fires twice) are safe.
        ECSubSwitchesSyncedSensor calls sub_switches_synced() to read state.
        """
        if self._pending_sub_switch_restores > 0:
            self._pending_sub_switch_restores -= 1
            _LOGGER.debug(
                "EC sub-switch restore complete; %d remaining",
                self._pending_sub_switch_restores,
            )

    def sub_switches_synced(self) -> bool:
        """Return True when all registered EC sub-switches have completed
        their deferred restore.

        Counter population is dynamic (see
        register_sub_switch_for_restore_accounting).
        """
        return self._pending_sub_switch_restores == 0

    @property
    def observation_mode(self) -> bool:
        """Whether observation mode is active (sensors only, no actions)."""
        return self._observation_mode

    @observation_mode.setter
    def observation_mode(self, value: bool) -> None:
        """Set observation mode."""
        self._observation_mode = value
        _LOGGER.info("Energy Coordinator observation mode: %s", value)

    # ------------------------------------------------------------------
    # OC Phase 5 Pillar A — sibling-coordinator handshake
    # ------------------------------------------------------------------

    @callback
    def _on_optimizer_intent(self, intent: dict) -> None:
        """Dispatcher callback for SIGNAL_OPTIMIZER_INTENT.

        Evaluates ``honor_optimizer_intent`` and fires
        ``SIGNAL_OPTIMIZER_INTENT_VETO`` when this coordinator refuses.
        Defensively guards against malformed payloads so the broker can
        never crash a sibling.
        """
        try:
            if not isinstance(intent, dict):
                return
            # B-H1 fix-up: L1 inertness. At shadow/advisory the broker
            # only dispatches intents for observability — no actuation
            # happens, so a veto would be advisory-only AND would inflate
            # the L1 log surface (3 sibling INFO lines + 3 veto dispatches
            # per finding per cycle). Skip both. DEBUG retained so
            # adversarial reviews can still observe the path.
            eff = intent.get("effective_level")
            if eff in ("advisory", "shadow"):
                _LOGGER.debug(
                    "Energy: skipping intent honor at L1 effective_level=%s "
                    "(action_id=%s target=%s)",
                    eff,
                    intent.get("action_id"),
                    intent.get("target_entity"),
                )
                return
            if self.honor_optimizer_intent(intent):
                return
            action_id = intent.get("action_id")
            if not action_id:
                return
            async_dispatcher_send(
                self.hass,
                SIGNAL_OPTIMIZER_INTENT_VETO,
                {
                    "action_id": action_id,
                    "vetoed_by": "energy",
                    "reason": self._last_veto_reason or "energy_policy",
                },
            )
            _LOGGER.info(
                "Optimizer intent vetoed by Energy (action_id=%s reason=%s "
                "target=%s)",
                action_id,
                self._last_veto_reason,
                intent.get("target_entity"),
            )
        except Exception:  # noqa: BLE001 — never crash sibling on broker intent
            _LOGGER.debug(
                "Energy._on_optimizer_intent raised", exc_info=True,
            )

    def honor_optimizer_intent(self, intent: dict) -> bool:
        """Return True to ACK (allow), False to VETO an Optimizer intent.

        Default vetoes (Pillar A safe-defaults from the plan, plus the
        D7(a) coverage broadening from the fix-up pass):
            * ``self._observation_mode`` is True — veto everything.
            * The intent targets an EVSE *surface* (configured switch
              OR span_breaker) AND any of: (a) off-peak charge window
              is active, (b) load-shedding is active. EVSE-surface
              actuation must not race the EV-charging policy or the
              load-shed bookkeeping.
            * The intent targets a smart-plug entity currently under
              active load-shed control (``SmartPlugController._plugs``
              with shed state engaged) — the load-shed controller owns
              that plug while shedding.
            * The intent targets a battery-strategy entity (storage
              mode, reserve SOC, charge-from-grid, grid-enabled).
            * TOU period is unknown OR the lookup raised AND the
              target is an EVSE surface — fail closed (M-5 / A-M1 /
              B-M2). A degraded TOU signal must not silently allow the
              optimizer to actuate the EV plug at the wrong time.

        Read-only — never mutates state (except a rate-limited WARN
        line tracked on the coordinator), never raises. Treats unknown
        payload shapes as "no objection" (return True). The optimizer's
        broker treats no-response as proceed, so an exception inside
        ``honor_optimizer_intent`` cannot wedge the broker.
        """
        # Reset the per-call veto reason so callers reading
        # ``_last_veto_reason`` after a False return see the correct
        # explanation.
        self._last_veto_reason = None

        try:
            target = (intent.get("target_entity") or "").strip()
        except Exception:  # noqa: BLE001
            return True
        if not target:
            return True

        # (a) Blanket observation-mode veto.
        if self._observation_mode:
            self._last_veto_reason = "observation_mode"
            return False

        # (b) EVSE-surface veto — broadened per D7(a). Surface includes
        # the configured ``switch`` AND the ``span_breaker`` so the
        # optimizer can't bypass the EV-charging policy by flipping the
        # breaker. Veto fires during off-peak window OR while load
        # shedding is active (NOT only period=="off_peak").
        try:
            evse_surfaces: set[str] = set()
            for cfg in self._ev._evse.values():
                if not isinstance(cfg, dict):
                    continue
                sw = cfg.get("switch")
                if sw:
                    evse_surfaces.add(sw)
                br = cfg.get("span_breaker")
                if br:
                    evse_surfaces.add(br)
        except Exception:  # noqa: BLE001
            evse_surfaces = set()

        if target in evse_surfaces:
            # M-5 / A-M1 / B-M2 fail-closed: TOU period unknown OR
            # exception → veto. We MUST never actuate an EVSE surface
            # with degraded TOU signal.
            period = None
            tou_degraded = False
            try:
                period = self._tou.get_current_period()
            except Exception:  # noqa: BLE001
                tou_degraded = True
            if period is None:
                tou_degraded = True
            try:
                shed_active = bool(self.load_shedding_active)
            except Exception:  # noqa: BLE001
                shed_active = False
            if tou_degraded:
                self._maybe_warn_degraded("tou_period_unknown")
                self._last_veto_reason = "evse_tou_period_unknown"
                return False
            if period == "off_peak":
                self._last_veto_reason = "evse_offpeak_charge_window"
                return False
            if shed_active:
                self._last_veto_reason = "evse_load_shed_active"
                return False

        # (c) Smart-plug-under-active-load-shed veto — D7(a)(ii).
        # The load-shed controller currently owns any plug it has
        # paused (the optimizer must not flip them back ON), and the
        # plug roster itself (``_plugs``) is the canonical inventory.
        # We veto the entire active set so a controlled plug can't be
        # toggled by the optimizer mid-shed.
        try:
            plugs_under_shed: set[str] = set()
            if bool(self._smart_plugs._paused_by_us):
                plugs_under_shed.update(self._smart_plugs._paused_by_us)
            if bool(self._smart_plugs._paused_by_fill_priority):
                plugs_under_shed.update(
                    self._smart_plugs._paused_by_fill_priority,
                )
            # load-shedding-correctness D1: dedicated load-shed owner.
            if bool(self._smart_plugs._paused_by_load_shed):
                plugs_under_shed.update(
                    self._smart_plugs._paused_by_load_shed,
                )
            # 4th-pass MEDIUM: drain-protected plugs were omitted — the
            # optimizer could un-pause a battery-drain-paused plug.
            drain_paused = getattr(
                self._smart_plugs, "_paused_by_battery_drain", None,
            )
            if drain_paused:
                plugs_under_shed.update(drain_paused)
        except Exception:  # noqa: BLE001
            plugs_under_shed = set()
        if target in plugs_under_shed:
            self._last_veto_reason = "smart_plug_under_load_shed"
            return False

        # (d) Battery-strategy write veto. The battery strategy machine
        # owns these entities; the optimizer can read them but must not
        # write them at any rung. A-M2 fix-up: resolve fresh from
        # ``entry.options`` per call so a runtime options update is
        # honored without a coordinator restart (no retained snapshot).
        try:
            battery_writeables = self._resolve_battery_writeables_live()
        except Exception:  # noqa: BLE001
            battery_writeables = set()
        if target in battery_writeables:
            self._last_veto_reason = "battery_strategy_write"
            return False

        return True

    def _resolve_battery_writeables_live(self) -> set[str]:
        """A-M2 fix-up: resolve battery-strategy writeable entities from
        live entry options (NOT the cached ``self._entity_config``) so
        operator updates take effect without a coordinator restart.

        Falls back to the cached config if no Coordinator-Manager entry
        is loaded yet (boot path); the fallback preserves the
        pre-fix-up behavior.
        """
        from ..const import (
            CONF_ENTRY_TYPE,
            DOMAIN,
            ENTRY_TYPE_COORDINATOR_MANAGER,
        )
        out: set[str] = set()
        try:
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                merged = {**(entry.data or {}), **(entry.options or {})}
                if (
                    merged.get(CONF_ENTRY_TYPE)
                    != ENTRY_TYPE_COORDINATOR_MANAGER
                ):
                    continue
                for key in (
                    CONF_ENERGY_STORAGE_MODE_ENTITY,
                    CONF_ENERGY_RESERVE_SOC_ENTITY,
                    CONF_ENERGY_CHARGE_FROM_GRID_ENTITY,
                    CONF_ENERGY_GRID_ENABLED_ENTITY,
                ):
                    val = merged.get(key)
                    if val:
                        out.add(str(val))
                break
        except Exception:  # noqa: BLE001
            return out
        if not out:
            # Boot fallback — cached config snapshot.
            try:
                for key in (
                    CONF_ENERGY_STORAGE_MODE_ENTITY,
                    CONF_ENERGY_RESERVE_SOC_ENTITY,
                    CONF_ENERGY_CHARGE_FROM_GRID_ENTITY,
                    CONF_ENERGY_GRID_ENABLED_ENTITY,
                ):
                    val = self._entity_config.get(key)
                    if val:
                        out.add(str(val))
            except Exception:  # noqa: BLE001
                pass
        return out

    def _maybe_warn_degraded(self, reason: str) -> None:
        """M-5 rate-limited WARN once when veto inputs degrade.

        Suppresses repeats inside a rolling window (default 5 min) so a
        persistently-degraded TOU signal logs once per window, not once
        per intent.
        """
        try:
            from homeassistant.util import dt as dt_util
            now = dt_util.utcnow()
        except Exception:  # noqa: BLE001
            return
        from datetime import timedelta
        window = timedelta(minutes=5)
        last_map = getattr(self, "_honor_degraded_warn_at", None)
        if not isinstance(last_map, dict):
            last_map = {}
            self._honor_degraded_warn_at = last_map
        last = last_map.get(reason)
        if last is not None and (now - last) < window:
            return
        last_map[reason] = now
        _LOGGER.warning(
            "Energy honor_optimizer_intent: degraded input — %s "
            "(veto fail-closed)",
            reason,
        )

    @property
    def occupancy_weighted(self) -> bool:
        """Whether occupancy-weighted prediction is active."""
        return self._occupancy_weighted

    @occupancy_weighted.setter
    def occupancy_weighted(self, value: bool) -> None:
        """Set occupancy-weighted prediction mode."""
        self._occupancy_weighted = value
        _LOGGER.info("Energy occupancy-weighted prediction: %s", value)

    # ------------------------------------------------------------------
    # v5.7.1 — Energy Saver Pre-Cool (EC-owned operator surfaces).
    # Replaces the retired solar_banking_enabled property/setter.
    # ------------------------------------------------------------------

    @property
    def energy_precool_enabled(self) -> bool:
        """Whether Energy Saver Pre-Cool is enabled (operator master toggle).

        Read by HVACPredictor._is_energy_precool_enabled() to short-
        circuit the unified pre-cool branch in _check_pre_conditioning
        when the operator flips this OFF from the EC device card.
        """
        return self._energy_precool_enabled

    @energy_precool_enabled.setter
    def energy_precool_enabled(self, value: bool) -> None:
        """Set Energy Saver Pre-Cool master enable."""
        self._energy_precool_enabled = bool(value)
        _LOGGER.info("Energy Saver Pre-Cool master: %s", value)

    @property
    def energy_precool_offset(self) -> float:
        """Operator-configured pre-cool offset (°F; sign-convention negative)."""
        return self._energy_precool_offset

    @energy_precool_offset.setter
    def energy_precool_offset(self, value: float) -> None:
        """Set Energy Saver Pre-Cool offset (°F)."""
        try:
            self._energy_precool_offset = float(value)
        except (TypeError, ValueError):
            from .hvac_const import DEFAULT_ENERGY_PRECOOL_OFFSET
            self._energy_precool_offset = DEFAULT_ENERGY_PRECOOL_OFFSET
        _LOGGER.info(
            "Energy Saver Pre-Cool offset: %.2f°F",
            self._energy_precool_offset,
        )

    @property
    def energy_precool_scope(self) -> str:
        """Operator-configured pre-cool scope (one of three values)."""
        return self._energy_precool_scope

    @energy_precool_scope.setter
    def energy_precool_scope(self, value: str) -> None:
        """Set Energy Saver Pre-Cool scope. Invalid values fall back to default."""
        from .hvac_const import (
            DEFAULT_ENERGY_PRECOOL_SCOPE,
            ENERGY_PRECOOL_SCOPE_VALUES,
        )
        if value in ENERGY_PRECOOL_SCOPE_VALUES:
            self._energy_precool_scope = value
        else:
            self._energy_precool_scope = DEFAULT_ENERGY_PRECOOL_SCOPE
        _LOGGER.info(
            "Energy Saver Pre-Cool scope: %s", self._energy_precool_scope,
        )

    @property
    def delivery_rate(self) -> float:
        """Current delivery + transmission rate per kWh."""
        from .energy_const import PEC_FIXED_CHARGES
        return PEC_FIXED_CHARGES["delivery_per_kwh"] + PEC_FIXED_CHARGES["transmission_per_kwh"]

    # =========================================================================
    # Monitoring accessors (consumption, EV, L1 charger)
    # =========================================================================

    def _get_state_float(self, entity_id: str | None) -> float | None:
        """Get numeric state from entity. None entity_id → None (v4.3.1)."""
        if entity_id is None:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        try:
            return float(state.state)
        except (ValueError, TypeError):
            return None

    @property
    def total_consumption_kw(self) -> float | None:
        """Total home consumption from Envoy CT (raw entity value).

        v4.5.0 unit-consistency note: this is mis-named historically — it
        returns the entity's raw state, which may be W or kW depending on
        firmware. Callers that need true kW must read the underlying
        entity's unit_of_measurement and scale, OR use total_consumption_w
        below which always returns W. Renaming this property is deferred
        to v4.6.0 to avoid breaking external sensor automations.
        """
        return self._get_state_float(self._entity_grid_consumption)

    @property
    def total_consumption_w(self) -> float | None:
        """Total home consumption normalized to W.

        v4.5.0 unit-consistency: scales kW → W via unit_of_measurement
        attribute check. Use this for any threshold math.
        """
        eid = self._entity_grid_consumption
        if eid is None:
            return None
        state = self.hass.states.get(eid)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        try:
            value = float(state.state)
        except (ValueError, TypeError):
            return None
        uom = state.attributes.get("unit_of_measurement", "")
        if uom in ("kW", "kw"):
            value *= 1000.0
        return value

    @property
    def net_consumption_kw(self) -> float | None:
        """Net consumption (positive=importing, negative=exporting).

        Unit-consistency note: despite the ``_kw`` suffix this returns the
        RAW Envoy entity state, which may be W or kW depending on firmware
        (same historical trap as ``total_consumption_kw``). It is NOT a
        true-kW value. For unit-correct kW use ``net_power_w`` (always W)
        and divide by 1000 at the boundary — which the net-consumption
        display sensor now does. Kept as-is to avoid breaking any external
        reader; do not introduce new callers.
        """
        return self._battery.net_power

    # EV-SENSOR-CLEANUP-1 (2026-08-16): evse_garage_{a,b}_power properties
    # removed — sole callers were EnergyEVChargeRate{A,B}Sensor (deleted
    # per AUDIT_ev_sensor_surface.md §Q1). ev_charging_status per-plug
    # power attrs read the same upstream entity via energy_pool
    # _get_evse_state with a v4.2.19 switch-status fallback (strict
    # superset behavior).

    @property
    def l1_charger_active(self) -> bool:
        """Whether any L1 charger socket is on (Moes plug, switch-only).

        EC-HOUSE-ENTITY-DEFAULTS-1 (Rev 5, 2026-10-13): reads the CONFIGURED
        L1 plug list off the SmartPlugController (sourced from
        CONF_ENERGY_L1_CHARGER_ENTITIES at setup) instead of the former
        module-level DEFAULT_L1_CHARGER_ENTITIES literal. On a 2nd install
        with no plugs configured, the list is empty and this returns False.
        """
        plugs = getattr(self._smart_plugs, "_plugs", None) or []
        for entity_id in plugs:
            if not entity_id:
                continue
            state = self.hass.states.get(entity_id)
            if state is not None and state.state == "on":
                return True
        return False

    @property
    def load_shedding_active(self) -> bool:
        """Whether any load shedding is active (pool reduced, EVs paused, plugs paused).

        load-shedding-correctness D1: now reads from `_paused_by_load_shed`
        (the dedicated load-shed pause-owner) instead of `_paused_by_us`
        (the TOU pause-owner). Pre-fix this property would report True
        for any TOU-paused EVSE/plug — wrong semantics.
        """
        return (
            self._pool.state != "normal"
            or bool(self._ev._paused_by_load_shed)
            or bool(self._smart_plugs._paused_by_load_shed)
        )

    @property
    def load_shedding_status(self) -> dict[str, Any]:
        """Load shedding status for sensors."""
        active_loads: list[str] = []
        if self._load_shedding_active_level > 0:
            active_loads = LOAD_SHEDDING_PRIORITY[:self._load_shedding_active_level]
        return {
            "enabled": self._load_shedding_enabled,
            "active": self._load_shedding_active_level > 0,
            "level": self._load_shedding_active_level,
            "max_levels": len(LOAD_SHEDDING_PRIORITY),
            "shed_loads": active_loads,
            "threshold_kw": self._get_effective_shedding_threshold(),
            "configured_threshold_kw": self._load_shedding_threshold_kw,
            "learned_threshold_kw": self._learned_threshold_kw,
            "mode": self._load_shedding_mode,
            "sustained_minutes": self._load_shedding_sustained_minutes,
            "sustained_readings": len(self._sustained_import_readings),
            # load-shedding-correctness D4: dedicated load_shed pause-owner
            # surface + diagnostics so dashboards can distinguish a load-
            # shed pause from a TOU pause on the same device.
            "paused_by_load_shed_ev": list(self._ev._paused_by_load_shed),
            "paused_by_load_shed_plugs": list(
                self._smart_plugs._paused_by_load_shed
            ),
            "pool_pre_shed_speed": self._pool._original_speed,
            "last_release_reason": self._last_release_reason,
        }

    @property
    def battery_decision_status(self) -> dict[str, Any]:
        """Last battery decision for sensors."""
        return self._last_battery_decision

    def get_energy_summary(self) -> dict[str, Any]:
        """Return comprehensive energy state for diagnostics."""
        tou_info = self._tou.get_period_info()
        battery_status = self._battery.get_status()
        # v4.7.6 fix-up C-H1: thread target SOC for consistent rendering.
        # EC-SOC-LADDER-XVALIDATE-1 D2: read fill-priority through the safe
        # accessor once so this diagnostics snapshot cannot render an
        # inverted band. LOW fix (B-LOW): guard the accessor — a
        # malformed ladder must not take down get_energy_summary.
        try:
            _fp_safe = self.safely_ordered_ladder().get("fill_priority_soc")
        except Exception:  # noqa: BLE001
            _fp_safe = None
        _fp_summary = (
            int(_fp_safe) if _fp_safe is not None else self._fill_priority_soc
        )
        return {
            "tou": tou_info,
            "battery": battery_status,
            "pool": self._pool.get_status(),
            "ev": self._ev.get_status(
                fill_priority_target_soc=_fp_summary,
            ),
            "smart_plugs": self._smart_plugs.get_status(
                fill_priority_target_soc=_fp_summary,
            ),
            "circuits": self._circuits.get_status(),
            "generator": self._generator.get_status(),
            "billing": self._billing.get_status(),
            "forecast": self._predictor._get_current_prediction(),
            "accuracy": self._accuracy.get_status(),
            "hvac_constraint": self.hvac_constraint,
            "energy_situation": self._energy_situation,
            "load_shedding_active": self.load_shedding_active,
            "decision_interval_minutes": self._decision_interval,
            "tou_transitions_today": self._tou_transition_count,
            "envoy_available": self._battery.envoy_available,
            "envoy_unavailable_count": self._envoy_unavailable_count,
            "envoy_last_available": self._envoy_last_available,
            "observation_mode": self._observation_mode,
            "occupancy_weighted": self._occupancy_weighted,
            "power_profiles": self._power_profiles.get_status(),
            "evse_battery_hold": self._evse_battery_hold_active,
            "lifetime_production_entity": self._entity_lifetime_production,
        }


def _in_generator_exercise_window(now_local: datetime) -> bool:
    """NM alerts cycle 1 D7b: is ``now_local`` inside the weekly generator
    exercise window (``GENERATOR_EXERCISE_WINDOW``, local time)?"""
    from .energy_const import GENERATOR_EXERCISE_WINDOW  # noqa: PLC0415

    ranges = (GENERATOR_EXERCISE_WINDOW or {}).get(now_local.weekday()) or ()
    hhmm = now_local.strftime("%H:%M")
    for start, end in ranges:
        if start <= hhmm < end:
            return True
    return False
