"""Predictive sensors and weather pre-conditioning for HVAC Coordinator.

Generates pre-cool/pre-heat likelihood, comfort violation risk,
per-zone demand, and daily outcome measurements.

v3.8.5-H4: Initial implementation.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .energy_tou import above_bottom_rate, season_at
from .hvac_const import (
    DEFAULT_ENERGY_PRECOOL_OFFSET,
    DEFAULT_ENERGY_PRECOOL_SCOPE,
    ENERGY_PRECOOL_EXPORT_THRESHOLD_W,
    ENERGY_PRECOOL_HOUR_START,
    ENERGY_PRECOOL_SCOPE_AUTO_PV_TIERED,
    ENERGY_PRECOOL_SCOPE_OCCUPIED_ONLY,
    ENERGY_PRECOOL_SCOPE_VALUES,
    ENERGY_PRECOOL_SCOPE_WHOLE_HOUSE,
    MIN_DEADBAND,
    HVAC_CLIMATE_UNREADABLE_STATES,
    PRE_ARRIVAL_CALLER_SITES,
    PRE_ARRIVAL_LEG_MODES,
    PRE_ARRIVAL_PRECOOL_OFFSET_F,
    PRE_ARRIVAL_PRECOOL_STANDDOWN_ENABLED,
    PRE_ARRIVAL_PREHEAT_ENABLED,
    PRE_ARRIVAL_PREHEAT_OFFSET_F,
    PRE_ARRIVAL_STANDDOWN_MARGIN_F,
    PRE_ARRIVAL_UNREADABLE_MODES,
    S12_PRE_ARRIVAL_SITE,
    S13_PRE_ARRIVAL_SITE,
    SEASON_SHOULDER,
    SEASON_SUMMER,
    SEASON_WINTER,
    SEASONAL_DEFAULTS,
    SOLAR_BANK_FLOOR,
    SOLAR_BANK_SOC_MIN,
)
from .hvac_override import OverrideArrester
from .hvac_preset import PresetManager
from .hvac_setpoint import (
    apply_setpoint_guards,
    emit_set_preset_mode,
    emit_set_temperature,
)
from .hvac_zones import ZoneManager
from .signals import EnergyConstraint

_LOGGER = logging.getLogger(__name__)


# HVAC W1-C P1 — every thermostat write / "manual" read goes through the
# zone's thermostat profile (`hvac_strategy`). Lazy imports: the module set
# is reloaded by the test harnesses, so binding at import time could pin a
# stale strategy cache.
def _w1c_strategy(hass, entity_id):
    from .hvac_strategy import strategy_for  # noqa: PLC0415
    return strategy_for(hass, entity_id)


def _w1c_applied(result) -> bool:
    """Old funnel bool: True = issued (APPLIED), False = gate-deferred."""
    from .hvac_strategy import WriteStatus  # noqa: PLC0415
    return result.status == WriteStatus.APPLIED

def _num_or_none(value) -> float | None:
    """A numeric thermostat reading, or None (missing / non-numeric / NaN)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out:  # NaN
        return None
    return out


# Pre-conditioning thresholds
PRECOOL_FORECAST_HIGH: float = 90.0  # F — trigger pre-cool above this
PREHEAT_FORECAST_LOW: float = 35.0  # F — trigger pre-heat below this
PRECOOL_SOC_MIN: int = 30  # % — minimum battery SOC to allow pre-cool
PEAK_HOUR_START: int = 14  # 2PM — peak window start
PEAK_HOUR_END: int = 19  # 7PM — peak window end
PRECOOL_LEAD_HOURS: int = 2  # hours before peak to start pre-cooling
PREHEAT_LEAD_HOURS: int = 1  # hours before off-peak ends to start pre-heating
OFF_PEAK_END_HOUR: int = 6  # 6AM — typical off-peak end


@dataclass
class HVACOutcome:
    """Daily outcome measurement for HVAC performance."""

    date: str
    zone_satisfaction_pct: float  # % of cycle checks where zones were in-band
    total_overrides: int
    total_ac_resets: int
    energy_mode_minutes: dict[str, int]  # mode -> minutes spent in that mode
    pre_cool_triggered: bool
    pre_heat_triggered: bool


class HVACPredictor:
    """Generates predictive HVAC data and triggers pre-conditioning.

    Called from the HVAC decision cycle every 5 minutes.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        zone_manager: ZoneManager,
        preset_manager: PresetManager,
        override_arrester: OverrideArrester | None = None,
        net_power_entity: str | None = None,
        # v4.5.10: 3 new tunables (was hardcoded module constants)
        solar_bank_floor: float = SOLAR_BANK_FLOOR,
        solar_bank_soc_min: int = SOLAR_BANK_SOC_MIN,
        precool_forecast_high: float = PRECOOL_FORECAST_HIGH,
        preheat_forecast_low: float = PREHEAT_FORECAST_LOW,
    ) -> None:
        """Initialize predictor.

        v4.2.29: net_power_entity is optional. When None (e.g., Energy
        Coordinator disabled or envoy validation failed), solar-banking
        decisions cannot read live net power and are skipped — fail-safe
        rather than reading from a wrong-serial fallback that resolves to
        a non-existent entity.
        """
        self.hass = hass
        self._zone_manager = zone_manager
        self._preset_manager = preset_manager
        self._override_arrester = override_arrester

        # Current predictions
        self._pre_cool_likelihood: int = 0
        self._comfort_violation_risk: str = "low"
        self._zone_demand: dict[str, str] = {}  # zone_id -> "low"|"medium"|"high"

        # Pre-conditioning state
        self._pre_cool_active: bool = False
        self._pre_heat_active: bool = False
        self._pre_cool_triggered_today: bool = False
        self._pre_heat_triggered_today: bool = False
        self._pre_cool_skip_reason: str = "boot"  # obs: "" if firing

        # Daily outcome tracking
        self._in_band_checks: int = 0
        self._total_checks: int = 0
        self._energy_mode_start: str = ""
        self._energy_mode_minutes: dict[str, int] = {}
        self._last_outcome_date: str = ""
        self._last_outcome: HVACOutcome | None = None

        # Outdoor temp sensor
        self._outdoor_temp_entity: str = ""

        # v4.7.8 D8: EgressManager reference (set via set_egress_manager).
        # Used to skip predictive set_temperature dispatch for paused zones.
        self._egress_manager = None

        # v3.17.0: Zone-specific pre-conditioning tracking
        self._pre_conditioning_zones: set[str] = set()

        # Pre-arrival fan visibility (consumed by diagnostic sensor)
        self._last_fan_activation_rooms: list[str] = []
        self._last_fan_skipped_rooms: list[dict[str, Any]] = []
        self._energy_precool_zones: set[str] = set()  # v5.7.1 rename
        # v5.7.1 fix-up (LOW): dropped dead `_solar_bank_triggered_today`.
        self._net_power_entity: str | None = net_power_entity or None
        # v4.5.10: configurable tunables (URA mirror pattern: install-time
        # seeds; future Number entities can write to these instance attrs).
        self._solar_bank_floor: float = float(solar_bank_floor)
        self._solar_bank_soc_min: int = int(solar_bank_soc_min)
        self._precool_forecast_high: float = float(precool_forecast_high)
        self._preheat_forecast_low: float = float(preheat_forecast_low)
        # v5.7.1: renamed banking trackers -> pre-cool trackers.
        self._last_precool_gate_enabled: bool = True
        self._last_precool_zones: set[str] = set()
        # Tier 1 review HIGH-1: one-shot post-restart reconciliation flag.
        # `_last_banked_zones` is RAM-only — a restart mid-bank with the
        # gate subsequently flipped OFF would never release. On the first
        # eval after startup, if gate is OFF and any zone's live setpoints
        # are below baseline by > 0.5°F (in the banking direction), treat
        # them as banked-and-orphaned and release them once.
        self._first_eval_done: bool = False
        # HC pre-conditioning master gate (parent of weather/banking/
        # pre-arrival/pre-heat). Tracks last-cycle gate state + last-cycle
        # in-flight pre-conditioning zones so a mid-window flip-OFF can
        # release zones to baseline within ONE cycle (operator-required
        # parity with the solar banking sibling toggle). See
        # PLANNING_hc_precool_toggle_oc_observability.md (D1 disposition).
        self._last_pre_conditioning_gate_enabled: bool = True
        self._last_pre_conditioning_zones: set[str] = set()
        # Tier 1 review CRITICAL-1: HVAC coordinator backref so the
        # release path can source the TRUE baseline (the house-state
        # preset's configured range, CPR D3c) rather than the LIVE
        # thermostat setpoints (which already reflect the banked values — a
        # same-cycle re-write would be a no-op). Wired post-construction via
        # `set_hvac_coord`.
        self._hvac_coord = None
        # HVAC-PRECOOL-STANDDOWN-WHEN-COOL-1 D4: per-cycle list of pre-arrival
        # leg skips (zone, leg, reason, T, effective_low/high, margin, mode).
        self._last_prearrival_skips: list[dict[str, Any]] = []
        # D2 (rev-2 M2): one `pre_arrival_standdown` activity row per
        # pre-arrival set MEMBERSHIP — set on write, cleared at the top of the
        # pre-arrival block for every zone no longer in the set.
        self._standdown_logged: set[str] = set()
        # D2 band_inverted INFO: once per membership (same discharge).
        self._band_inverted_logged: set[str] = set()
        # D4 display counters (RESTART-SAFETY-DOCTRINE-1 DailyCounter).
        from .coordinator_diagnostics import DailyCounter as _DC  # noqa: PLC0415
        self._prearrival_standdowns_today = _DC(
            name="hvac.prearrival_standdowns_today", persist=False,
            reason="display counter; a stand-down is re-evaluated every pass",
        )
        self._precool_writes_today = _DC(
            name="hvac.precool_writes_today", persist=False,
            reason="display counter of pre-arrival cool writes; the excursion "
                   "rows are the durable record",
        )
        self._preheat_writes_today = _DC(
            name="hvac.preheat_writes_today", persist=False,
            reason="display counter of pre-arrival heat writes; the excursion "
                   "rows are the durable record",
        )

    def set_outdoor_temp_entity(self, entity_id: str) -> None:
        """Set outdoor temperature sensor entity."""
        self._outdoor_temp_entity = entity_id

    def set_hvac_coord(self, hvac_coord) -> None:
        """Wire HVAC coordinator backref.

        Tier 1 review CRITICAL-1: the banking release path reads the
        coordinator's house state to resolve the TRUE baseline (the
        configured range of the house-state target preset). CPR D3c retired
        the per-zone emitted-range map it used to prefer.
        """
        self._hvac_coord = hvac_coord

    def _freeze_active(self) -> bool:
        """Current freeze-active state from HC; False when unwired.

        feature/freeze-floor: predictive setpoint emissions (banking restore,
        pre-cool, pre-heat) pass this to the chokepoint so they inherit the
        freeze floor. None-safe (freeze treated inactive before wiring).
        """
        coord = self._hvac_coord
        return bool(getattr(coord, "freeze_active", False)) if coord else False

    def set_egress_manager(self, egress_manager) -> None:
        """v4.7.8 D8: Wire EgressManager so predictive set_temperature
        dispatches can skip zones we paused via the egress feature.
        """
        self._egress_manager = egress_manager

    def flush_daily_outcome(self) -> None:
        """Store yesterday's outcome before zone counters are reset.

        Called from hvac.py's daily reset block so zone override/reset
        counts are captured before ZoneManager.reset_daily_counters() zeros them.
        """
        if self._last_outcome_date:
            self._store_daily_outcome()

    async def update(
        self,
        energy_constraint: EnergyConstraint | None,
        house_state: str,
        pre_arrival_zones: set[str] | None = None,
        zone_intelligence_enabled: bool = True,
    ) -> None:
        """Run prediction cycle.

        Called from the HVAC decision cycle every 5 minutes.
        """
        now = dt_util.now()

        # Daily reset (outcome storage is done via flush_daily_outcome()
        # called from hvac.py before zone counters are zeroed)
        today = now.date().isoformat()
        if today != self._last_outcome_date:
            self._last_outcome_date = today
            self._in_band_checks = 0
            self._total_checks = 0
            self._energy_mode_minutes.clear()
            self._pre_cool_triggered_today = False
            self._pre_heat_triggered_today = False
            self._pre_cool_active = False
            self._pre_heat_active = False
            # v5.7.1 fix-up (LOW): _solar_bank_triggered_today removed.

        # Cycle EC/HC reboot pickup — D2 #12. One-shot post-restart pass:
        # derive triggered_today flags from the clock so we do not re-fire
        # a daily-once trigger after rebooting past its window. Pure
        # function of current time + completion semantics; mirrors v5.3.7
        # always-register philosophy (idempotent re-eval).
        # NOTE: `_reboot_pickup_done` is lazily declared on the instance
        # here (not in __init__) to keep the public init body short — the
        # v4.5.10 test_predictor_has_4_v4510_runtime_fields check window is
        # 3000 chars from `def __init__` and we must not push fields past
        # it.
        if not getattr(self, "_reboot_pickup_done", False):
            self._reboot_pickup_done = True
            hour = now.hour
            # Cool window already passed today → mark triggered.
            # Inside lead window → leave False (one re-fire is acceptable).
            if hour >= PEAK_HOUR_START:
                self._pre_cool_triggered_today = True
            # Heat window already passed today (window completes before
            # OFF_PEAK_END_HOUR).
            if hour >= OFF_PEAK_END_HOUR:
                self._pre_heat_triggered_today = True
            _LOGGER.info(
                "HVAC reboot-pickup: hour=%d → cool_triggered=%s, "
                "heat_triggered=%s",
                hour, self._pre_cool_triggered_today,
                self._pre_heat_triggered_today,
            )

        # Track energy mode time
        if energy_constraint:
            mode = energy_constraint.mode
            self._energy_mode_minutes[mode] = (
                self._energy_mode_minutes.get(mode, 0) + 5
            )

        # Update predictions
        self._update_pre_cool_likelihood(energy_constraint, now)
        self._update_comfort_violation_risk(energy_constraint)
        self._update_zone_demand(now)
        self._track_zone_satisfaction()

        # Check pre-conditioning triggers (zone-specific in v3.17.0)
        await self._check_pre_conditioning(
            energy_constraint, house_state, now,
            pre_arrival_zones=pre_arrival_zones or set(),
            zone_intelligence_enabled=zone_intelligence_enabled,
        )

    def _update_pre_cool_likelihood(
        self,
        constraint: EnergyConstraint | None,
        now,
    ) -> None:
        """Compute pre-cool likelihood percentage.

        Combines: forecast high temp, TOU peak proximity, battery SOC.
        """
        likelihood = 0
        forecast_high = constraint.forecast_high_temp if constraint else None

        # Forecast temperature component (0-40%)
        # v4.5.10: threshold is now self._precool_forecast_high (configurable).
        if forecast_high is not None:
            if forecast_high >= self._precool_forecast_high + 10:
                likelihood += 40
            elif forecast_high >= self._precool_forecast_high:
                pct = (forecast_high - self._precool_forecast_high) / 10
                likelihood += int(pct * 40)

        # Time proximity to peak (0-30%)
        hour = now.hour
        hours_to_peak = PEAK_HOUR_START - hour
        if 0 < hours_to_peak <= PRECOOL_LEAD_HOURS:
            likelihood += 30
        elif hours_to_peak == 0 or (PEAK_HOUR_START <= hour < PEAK_HOUR_END):
            likelihood += 15  # Already in peak

        # Battery SOC component (0-20%)
        soc = constraint.soc if constraint else None
        if soc is not None:
            if soc < PRECOOL_SOC_MIN:
                likelihood += 20  # Low battery = more reason to pre-cool
            elif soc < 50:
                likelihood += 10

        # Season bonus (0-10%)
        season = self._preset_manager.current_season
        if season == SEASON_SUMMER:
            likelihood += 10

        self._pre_cool_likelihood = min(likelihood, 100)

    def _update_comfort_violation_risk(
        self, constraint: EnergyConstraint | None,
    ) -> None:
        """Compute comfort violation risk level.

        Based on current energy constraint mode and zone conditions.
        """
        if constraint is None or constraint.mode == "normal":
            self._comfort_violation_risk = "low"
            return

        # Check zone temperatures against setpoints
        violation_count = 0
        for zone in self._zone_manager.zones.values():
            if zone.current_temperature is None or zone.target_temp_high is None:
                continue
            delta = zone.current_temperature - zone.target_temp_high
            if delta > 2.0:
                violation_count += 1

        if violation_count >= 2 or constraint.mode == "shed":
            self._comfort_violation_risk = "high"
        elif violation_count >= 1 or constraint.mode == "coast":
            self._comfort_violation_risk = "medium"
        else:
            self._comfort_violation_risk = "low"

    def _update_zone_demand(self, now) -> None:
        """Compute per-zone demand based on outdoor trend and indoor delta."""
        outdoor_temp = self._get_outdoor_temp()
        self._zone_demand.clear()

        for zone_id, zone in self._zone_manager.zones.items():
            if zone.current_temperature is None or zone.target_temp_high is None:
                self._zone_demand[zone_id] = "unknown"
                continue

            indoor_delta = zone.current_temperature - zone.target_temp_high

            # Factor outdoor temperature
            outdoor_factor = 0
            if outdoor_temp is not None:
                if outdoor_temp > 95:
                    outdoor_factor = 2
                elif outdoor_temp > 85:
                    outdoor_factor = 1

            # Demand level
            total = indoor_delta + outdoor_factor
            if total >= 4:
                self._zone_demand[zone_id] = "high"
            elif total >= 2:
                self._zone_demand[zone_id] = "medium"
            else:
                self._zone_demand[zone_id] = "low"

    def _track_zone_satisfaction(self) -> None:
        """Track how many zones are within comfortable range."""
        self._total_checks += 1
        all_in_band = True

        for zone in self._zone_manager.zones.values():
            if zone.current_temperature is None:
                continue
            if zone.target_temp_high is not None:
                if zone.current_temperature > zone.target_temp_high + 2:
                    all_in_band = False
            if zone.target_temp_low is not None:
                if zone.current_temperature < zone.target_temp_low - 2:
                    all_in_band = False

        if all_in_band:
            self._in_band_checks += 1

    async def _check_pre_conditioning(
        self,
        constraint: EnergyConstraint | None,
        house_state: str,
        now,
        pre_arrival_zones: set[str] | None = None,
        zone_intelligence_enabled: bool = True,
    ) -> None:
        """Zone-specific pre-conditioning: weather, solar banking, pre-arrival.

        v3.17.0: Refactored to be zone-aware with floor protection on all offsets.
        When zone_intelligence_enabled is False, only weather pre-cool runs
        (pre-existing feature). Solar banking and pre-arrival are ZI features.

        v4.5.7: Per-feature gating on house_state. Solar banking now runs
        regardless of away/vacation — its design intent is "store thermal
        mass when surplus solar has nowhere better to go," which is
        independent of occupancy and most valuable when nobody's home
        (line 346 comment was correct; the unconditional early-return
        was the bug). Other pre-conditioning features (weather, pre-arrival,
        pre-heat) are occupant-comfort-driven and keep their away-skip.
        """
        hour = now.hour
        season = self._preset_manager.current_season
        pre_arrival_zones = pre_arrival_zones or set()
        is_unoccupied = house_state in ("away", "vacation")

        # Reset tracking sets each cycle
        self._pre_conditioning_zones = set()
        # v5.7.1: renamed _solar_banking_zones → _energy_precool_zones.
        self._energy_precool_zones = set()
        self._last_fan_activation_rooms = []
        self._last_fan_skipped_rooms = []
        self._last_prearrival_skips = []
        # v5.7.1: per-cycle effective scope label (for the
        # energy_precool_scope_effective attr on the HVAC house-state
        # sensor). Default "n/a" — overwritten when the trigger fires.
        self._energy_precool_scope_effective: str = "n/a"

        # HC Pre-Conditioning master gate (D1). When the operator-facing
        # switch is OFF this short-circuits the ENTIRE pre-conditioning
        # decision chain — weather pre-cool, solar banking, pre-arrival,
        # pre-heat. Mirrors the EC Solar HVAC Banking sibling gate but at
        # a coarser (parent) level. Operator-required parity: a mid-window
        # flip-OFF must RELEASE any in-flight pre-conditioned zones to
        # their baseline range within ONE cycle (don't wait for the
        # natural peak / off-peak boundary). This mirrors
        # `_release_banked_zones` semantics for solar-banking; weather +
        # pre-arrival + pre-heat use the same baseline-write release.
        pre_cond_gate_on = self._is_pre_conditioning_enabled()
        if (
            not pre_cond_gate_on
            and self._last_pre_conditioning_gate_enabled
            and (
                self._last_pre_conditioning_zones
                or self._last_precool_zones
                or self._pre_cool_active
                or self._pre_heat_active
            )
        ):
            # Operator just flipped OFF mid-pre-cool/pre-heat → release
            # everything once. Includes the energy-pre-cool tracked set
            # so the parent gate is authoritative even over the EC-owned
            # energy-pre-cool gate (defense in depth: master "28" remains
            # the kill-switch above the unified pre-cool path).
            release_set = (
                set(self._last_pre_conditioning_zones)
                | set(self._last_precool_zones)
            )
            # HVAC W1/W2 finish fix-up 1 (D-L7): a PRE-ARRIVAL borrow ends
            # with an INV-B.2 trigger.
            _toks_m = getattr(self, "_banking_excursion_tokens", {}) or {}
            _pa_rel = {
                z for z in release_set
                if getattr(_toks_m.get(z), "caller_site", None) in PRE_ARRIVAL_CALLER_SITES
            }
            if _pa_rel:
                await self._release_banked_zones(
                    _pa_rel, trigger="pre_arrival_inactive",
                )
                # Fix-up 2 (N3): the arrival episode is spent — master
                # OFF->ON inside the window must not re-begin a pre-cool.
                _spend = getattr(self._hvac_coord, "_spend_pre_arrival_episode", None)
                if _spend is not None:
                    for _z in _pa_rel:
                        _spend(_z)
            release_set -= _pa_rel
            # HVAC-PRECOOL-STANDDOWN-WHEN-COOL-1 D1b (rev-2 M1): a zone with
            # no borrow (stood down, skipped, never began) has nothing to
            # release — `_release_banked_zones` with no token would write the
            # raw baseline (a Carrier manual hold on a zone that never
            # borrowed).
            for _z in sorted(release_set):
                if not self._zone_has_borrow_to_release(_z):
                    release_set.discard(_z)
                    _LOGGER.debug(
                        "HVAC: master-OFF release skips %s — no live borrow", _z,
                    )
            if release_set:
                await self._release_banked_zones(release_set)
            self._last_pre_conditioning_zones = set()
            self._last_precool_zones = set()
            # Clear in-flight flags so the natural peak/off-peak boundary
            # check doesn't double-release on a later cycle.
            if self._pre_cool_active:
                self._pre_cool_active = False
                _LOGGER.info(
                    "HVAC Pre-cool released: pre-conditioning master OFF",
                )
            if self._pre_heat_active:
                self._pre_heat_active = False
                _LOGGER.info(
                    "HVAC Pre-heat released: pre-conditioning master OFF",
                )
            # A-HIGH-1: also clear the daily-once "triggered_today" flags
            # so a same-day flip-back-ON can re-arm weather pre-cool /
            # pre-heat. Without this, the re-arm guards in
            # _should_weather_pre_cool / _should_pre_heat fail the
            # `not _*_triggered_today` check until the date rollover at
            # _update_outcomes, contradicting the D1 Live criterion
            # ("Flip back ON inside the pre-cool window → on the next
            # cycle, conditions-met branches re-engage").
            self._pre_cool_triggered_today = False
            self._pre_heat_triggered_today = False
        self._last_pre_conditioning_gate_enabled = pre_cond_gate_on
        if not pre_cond_gate_on:
            # Master gate OFF — all pre-conditioning branches skipped
            # this cycle. Tracking sets stay empty (already reset above).
            return

        # ====================================================================
        # v5.7.1 — Unified Energy Saver Pre-Cool (PV-aware, scope-aware)
        # ====================================================================
        # Replaces the v3.17.0 weather-pre-cool branch + the solar-banking
        # branch. Single trigger, single dispatch, single operator gate on
        # the EC device ("Energy Saver Pre-Cool"). PV surplus is REQUIRED
        # in ALL reachable paths (I1) — no pure-forecast-heat trigger.
        # See PLANNING_v5.7.x_energy_pre_cool_unification.md (D1).
        # ====================================================================
        precool_gate_on = self._is_energy_precool_enabled()

        # Post-restart reconciliation. RAM-only `_last_precool_zones` is
        # empty on cold boot — if HA restarted mid-pre-cool and the
        # operator subsequently flipped the gate OFF, no release would
        # ever fire. On the FIRST eval after startup, if gate is OFF, scan
        # zones whose CURRENT live setpoints sit BELOW the resolved
        # baseline by > 0.5°F and treat them as orphan-banked. Bounded:
        # runs exactly once per process lifetime. Same shape as the
        # deleted banking reconciliation.
        if not self._first_eval_done:
            self._first_eval_done = True
            if not precool_gate_on:
                orphans: set[str] = set()
                for zone_id, zone in self._zone_manager.zones.items():
                    cur_high = getattr(zone, "target_temp_high", None)
                    if cur_high is None:
                        continue
                    baseline = self._resolve_baseline_range(zone_id)
                    if baseline is None:
                        continue
                    _base_low, base_high = baseline
                    if cur_high < base_high - 0.5:
                        orphans.add(zone_id)
                # HVAC-PRECOOL-STANDDOWN-WHEN-COOL-1 fix-up (D-M1): the D1b
                # rule — no token and no live row -> nothing to release (a
                # below-baseline setpoint with no borrow is a person's, e.g.
                # under Temp Arrester Override). The boot audit already closed
                # every S12/S13 BANKING row `stale_boot_release`.
                for _z in sorted(orphans):
                    if not self._zone_has_borrow_to_release(_z):
                        orphans.discard(_z)
                        _LOGGER.debug(
                            "HVAC: post-restart reconciliation skips %s — "
                            "no live borrow", _z,
                        )
                if orphans:
                    _LOGGER.info(
                        "HVAC: post-restart energy-pre-cool reconciliation — "
                        "releasing %d orphan zones (%s)",
                        len(orphans), sorted(orphans),
                    )
                    await self._release_banked_zones(orphans)
            self._last_precool_gate_enabled = precool_gate_on

        # Mid-cycle flip-OFF: release within one cycle (I5).
        if (
            not precool_gate_on
            and self._last_precool_gate_enabled
            and self._last_precool_zones
        ):
            # HVAC-PRECOOL-STANDDOWN-WHEN-COOL-1 D1c (review M1, R5): the
            # energy loop tracks a zone it visited even when a live
            # PRE-ARRIVAL borrow refused it; that borrow is owned by the
            # pre-arrival end path (mirror of the `_pa_rel` split above).
            _toks_c = getattr(self, "_banking_excursion_tokens", {}) or {}
            _rel_c = set(self._last_precool_zones)
            for _z in sorted(_rel_c):
                if getattr(_toks_c.get(_z), "caller_site", None) in PRE_ARRIVAL_CALLER_SITES:
                    _rel_c.discard(_z)
                    _LOGGER.debug(
                        "HVAC: energy pre-cool gate OFF leaves %s — a "
                        "pre-arrival borrow owns it", _z,
                    )
                # Fix-up (D-M1): the D1b rule — a zone the energy loop only
                # visited (setpoint_skip / foreign / stood down) has no
                # borrow; releasing it would write the raw baseline over a
                # person's setpoint.
                elif not self._zone_has_borrow_to_release(_z):
                    _rel_c.discard(_z)
                    _LOGGER.debug(
                        "HVAC: energy pre-cool gate OFF skips %s — no live "
                        "borrow", _z,
                    )
            if _rel_c:
                await self._release_banked_zones(_rel_c)
            self._last_precool_zones = set()
        self._last_precool_gate_enabled = precool_gate_on

        # Trigger + per-zone scope dispatch. Reads BOTH offset and scope
        # from EC once per cycle; the auto_pv_tiered branch re-reads
        # net power at per-zone dispatch time (I6, not cached from the
        # gate — operator-required so unoccupied-zone expansion only
        # happens during *current* export surplus).
        if precool_gate_on and self._should_energy_precool(constraint, now):
            offset_f = self._get_energy_precool_offset()
            scope = self._get_energy_precool_scope()
            net_power_now = self._get_net_power()
            export_surplus = (
                net_power_now < -ENERGY_PRECOOL_EXPORT_THRESHOLD_W
            )
            # Effective-scope label for the HVAC house-state sensor.
            if scope == ENERGY_PRECOOL_SCOPE_AUTO_PV_TIERED:
                self._energy_precool_scope_effective = (
                    "auto_pv_tiered(expanded)" if export_surplus
                    else "auto_pv_tiered(occupied_only)"
                )
            else:
                self._energy_precool_scope_effective = scope

            # snapshot: zones dict may be pruned by _handle_zm_zones_updated mid-await
            for zone_id, zone in list(self._zone_manager.zones.items()):
                # HVAC-ZONE-CONDITIONING-DEMAND-1 §2a row 8: SWAP pre-cool
                # occupancy gate to HVAC denomination — same decision path
                # as the preset-flip retreat (row 1).
                # Defensive read: fall back to lighting-fused for legacy
                # / fake test zones that lack the D1 sibling.
                _f8 = getattr(zone, "any_room_hvac_occupied", None)
                if _f8 is None:
                    _f8 = getattr(zone, "any_room_occupied", True)
                is_occupied = bool(_f8)
                if scope == ENERGY_PRECOOL_SCOPE_OCCUPIED_ONLY:
                    if not is_occupied:
                        continue  # comfort-first; never bank empty zones
                elif scope == ENERGY_PRECOOL_SCOPE_AUTO_PV_TIERED:
                    # Default: occupied always; unoccupied ONLY under
                    # real export surplus (the operator-coined
                    # "free banking" case).
                    if not is_occupied and not export_surplus:
                        continue
                # ENERGY_PRECOOL_SCOPE_WHOLE_HOUSE: no per-zone gate.

                await self._execute_zone_pre_cool(
                    zone, offset=offset_f, reason="energy_precool",
                )
                # Fix-up 1 (D-L2): a person-interrupted zone is not a
                # pre-cool zone — do not track it for release / display.
                if self._interrupt_latched(zone):
                    continue
                self._pre_conditioning_zones.add(zone_id)
                self._energy_precool_zones.add(zone_id)
                self._last_precool_zones.add(zone_id)

        # End pre-cool when peak starts (run regardless of house_state so
        # the _pre_cool_active flag clears even if the user came home
        # mid-event).
        if self._pre_cool_active and hour >= PEAK_HOUR_START:
            self._pre_cool_active = False
            _LOGGER.info("HVAC Pre-cool ended: peak period started")

        # --- ZI-only features below (guarded by toggle) ---
        if not zone_intelligence_enabled:
            return

        # Prune `_last_precool_zones` against the LIVE zone setpoint.
        # The pre-cool window closes at hour >= 14 but thermostats
        # remain banked until the next preset cycle naturally re-aligns
        # them. We detect "no longer banked" by comparing the zone's
        # CURRENT cool target to the resolved baseline: within 0.5°F →
        # not banked anymore. Zones written THIS cycle are excluded from
        # the prune scan (just-written live values still propagating).
        if self._last_precool_zones:
            just_banked = set(self._energy_precool_zones)
            for zone_id in list(self._last_precool_zones):
                if zone_id in just_banked:
                    continue
                zone = self._zone_manager.zones.get(zone_id)
                if zone is None:
                    self._last_precool_zones.discard(zone_id)
                    continue
                cur_high = getattr(zone, "target_temp_high", None)
                if cur_high is None:
                    continue
                baseline = self._resolve_baseline_range(zone_id)
                if baseline is None:
                    continue
                _base_low, base_high = baseline
                if cur_high >= base_high - 0.5:
                    self._last_precool_zones.discard(zone_id)

        # --- Pre-arrival (person-routed; skip when away/vacation as a defensive
        # belt — pre_arrival_zones should be empty during away anyway, but the
        # explicit gate documents the contract) ---
        # HVAC-PRECOOL-STANDDOWN-WHEN-COOL-1 D2 (rev-2 M2): the stand-down
        # row and the band_inverted INFO are once per pre-arrival set
        # MEMBERSHIP — discharged here for every zone that left the set.
        _pa_members = getattr(self._hvac_coord, "_pre_arrival_zones", None)
        if _pa_members is None:
            _pa_members = pre_arrival_zones
        self._standdown_logged &= set(_pa_members)
        self._band_inverted_logged &= set(_pa_members)
        if not is_unoccupied:
            # snapshot: zones dict may be pruned by _handle_zm_zones_updated mid-await
            for zone_id, zone in list(self._zone_manager.zones.items()):
                if zone_id in pre_arrival_zones:
                    # HVAC W1/W2 finish D4 (INV-B.1): ONE pre-arrival write,
                    # from the BASELINE. A repeat trigger (or any other live
                    # borrow on the zone) begins nothing — the old path
                    # re-wrote live - 2 on every pass (78 -> 76 -> 74 on
                    # 09-28). The person-interrupt latch is enforced inside
                    # `_execute_zone_pre_cool` (one site for both reasons).
                    from . import hvac_excursion as _ex_pa  # noqa: PLC0415
                    if not _ex_pa.is_borrow_active(zone_id):
                        _cool_out = await self._execute_zone_pre_cool(
                            zone, offset=PRE_ARRIVAL_PRECOOL_OFFSET_F,
                            reason="pre_arrival", from_baseline=True,
                        )
                        _heat_out = None
                        # D2 arrival pre-heat (INV-ONE-LEG): re-read the
                        # registry after the cool call — a cool begin owns
                        # the zone and the heat leg is not evaluated.
                        if (
                            PRE_ARRIVAL_PREHEAT_ENABLED
                            and not _ex_pa.is_borrow_active(zone_id)
                        ):
                            _heat_out = await self._execute_zone_pre_heat_arrival(zone)
                        await self._maybe_log_prearrival_standdown(
                            zone, _cool_out, _heat_out,
                        )
                    # Fans as comfort bridge (skip during sleep — Critique 5 fix)
                    if house_state != "sleep":
                        await self._activate_zone_fans(zone)
                    # Fix-up 1 (D-L2): not re-added while person-latched.
                    if not self._interrupt_latched(zone):
                        self._pre_conditioning_zones.add(zone_id)

        # --- Pre-heat (winter, before off-peak ends; occupant-comfort driven) ---
        if not is_unoccupied:
            outdoor_temp = self._get_outdoor_temp()
            if (
                not self._pre_heat_active
                and not self._pre_heat_triggered_today
                and season == SEASON_WINTER
                and outdoor_temp is not None
                and outdoor_temp <= self._preheat_forecast_low  # v4.5.10: configurable
                and OFF_PEAK_END_HOUR - PREHEAT_LEAD_HOURS <= hour < OFF_PEAK_END_HOUR
            ):
                self._pre_heat_active = True
                self._pre_heat_triggered_today = True
                _LOGGER.info(
                    "HVAC Pre-heat triggered: outdoor=%.0fF, hour=%d",
                    outdoor_temp, hour,
                )
                await self._execute_pre_heat()

        # End pre-heat when off-peak ends (run regardless of house_state for
        # the same reason as the pre-cool end-flag clear above)
        if self._pre_heat_active and hour >= OFF_PEAK_END_HOUR:
            self._pre_heat_active = False
            _LOGGER.info("HVAC Pre-heat ended: off-peak period ended")

        # Snapshot this cycle's in-flight pre-conditioning set so a
        # subsequent flip-OFF cycle (D1) can release all in-flight zones
        # via _release_banked_zones (baseline-write path). Includes the
        # banking-zone subset implicitly since _pre_conditioning_zones is
        # the superset in `_check_pre_conditioning`.
        self._last_pre_conditioning_zones = set(self._pre_conditioning_zones)

    def _should_energy_precool(
        self, constraint: EnergyConstraint | None, now,
    ) -> bool:
        """Unified PV-aware energy pre-cool trigger (v5.7.1).

        Replaces the v3.17.0 weather-pre-cool + solar-banking branches.
        PV surplus is REQUIRED (I1) — no pure-forecast-heat trigger.
        Forecast heat raises aggressiveness (lower SOC threshold) when
        also solar-rich.

        Season-gated to summer/shoulder. Hour-window: [10, 14). SOC
        floor: 30% on hot days (forecast >= self._precool_forecast_high)
        else 95% (cool-day banking). `constraint.mode == "normal"` keeps
        the inclement-weather hold (v5.5.0) compatible — non-normal
        modes prevent pre-cool.

        Sets _pre_cool_active + _pre_cool_triggered_today (daily-once
        flap guard, shared with the deleted weather-pre-cool path).
        """
        if constraint is None:
            self._pre_cool_skip_reason = "no_constraint"
            return False
        season = self._preset_manager.current_season
        if season not in (SEASON_SUMMER, SEASON_SHOULDER):
            self._pre_cool_skip_reason = "off_season"
            return False

        hour = now.hour
        if not (ENERGY_PRECOOL_HOUR_START <= hour < PEAK_HOUR_START):
            self._pre_cool_skip_reason = "outside_window"
            return False

        # v5.7.1 fix-up (D-HIGH-1): PV+mode BEFORE re-engagement gate.
        net_power = self._get_net_power()
        if net_power >= -ENERGY_PRECOOL_EXPORT_THRESHOLD_W:
            self._pre_cool_skip_reason = "no_pv_surplus"
            return False
        if getattr(constraint, "mode", "normal") != "normal":
            self._pre_cool_skip_reason = "mode_" + str(getattr(constraint, "mode", "normal"))
            return False

        if self._pre_cool_active and hour < PEAK_HOUR_START:
            self._pre_cool_skip_reason = ""
            return True  # already in-flight + still solar-rich + normal mode
        if self._pre_cool_active or self._pre_cool_triggered_today:
            self._pre_cool_skip_reason = "already_today"
            return False  # daily-once guard (same as weather-pre-cool)

        forecast_high = constraint.forecast_high_temp
        soc = constraint.soc

        # SOC floor — must have enough battery to safely cool from house
        # mass. Hot day → lower floor (we WANT to bank aggressively even
        # if the battery isn't full because peak-AC cost >> mid-day
        # discharge). Cool day → higher floor (banking only for grid-
        # export-avoidance reasons; need a nearly-full battery first).
        is_hot = (
            forecast_high is not None
            and forecast_high >= self._precool_forecast_high
        )
        soc_floor = PRECOOL_SOC_MIN if is_hot else self._solar_bank_soc_min
        # v5.7.1 fix-up (A2 MED): SOC=None FAILS cool-day floor (mirrors
        # old `(soc or 0) < soc_floor`); hot-day fires on None.
        if soc is None:
            if not is_hot:
                self._pre_cool_skip_reason = "soc_unknown_cool_day"
                return False
        elif soc < soc_floor:
            self._pre_cool_skip_reason = "soc_below_floor"
            return False

        self._pre_cool_skip_reason = ""
        self._pre_cool_active = True
        self._pre_cool_triggered_today = True
        _LOGGER.info(
            "Energy Saver Pre-Cool triggered: forecast_high=%s, hour=%d, "
            "soc=%s, net_power=%.0fW (exporting), is_hot=%s, soc_floor=%d",
            forecast_high, hour, soc, net_power, is_hot, soc_floor,
        )
        return True

    def _is_pre_conditioning_enabled(self) -> bool:
        """Master operator gate for ALL HC pre-conditioning branches.

        Reads `pre_conditioning_enabled` from the HVACCoordinator via the
        coordinator_manager registry (same accessor pattern as
        `_is_solar_banking_enabled`). Defaults to True when HC is not yet
        registered — fail-safe = preserve current behavior, never silently
        disable a feature because HC was slow to register at startup.
        See PLANNING_hc_precool_toggle_oc_observability.md (D1).
        """
        try:
            from ..const import DOMAIN
            manager = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            hvac = manager.coordinators.get("hvac") if (
                manager is not None and hasattr(manager, "coordinators")
            ) else None
            if hvac is None:
                return True
            return bool(getattr(hvac, "pre_conditioning_enabled", True))
        except Exception:
            # Any unexpected lookup failure → preserve current behavior.
            return True

    def _is_energy_precool_enabled(self) -> bool:
        """Master operator gate for the unified Energy Saver Pre-Cool branch.

        Reads `energy_precool_enabled` from the EnergyCoordinator via the
        coordinator_manager registry (same accessor pattern used by the EC
        sub-switches in switch.py). Defaults to True when EC is not yet
        registered — fail-safe = preserve current behavior, never silently
        disable a feature because EC was slow to register at startup.
        v5.7.1 replaces the deleted _is_solar_banking_enabled.
        """
        try:
            from ..const import DOMAIN
            from .hvac_const import DEFAULT_ENERGY_PRECOOL_ENABLED
            manager = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            energy = manager.coordinators.get("energy") if (
                manager is not None and hasattr(manager, "coordinators")
            ) else None
            if energy is None:
                return DEFAULT_ENERGY_PRECOOL_ENABLED
            return bool(getattr(
                energy, "energy_precool_enabled",
                DEFAULT_ENERGY_PRECOOL_ENABLED,
            ))
        except Exception:  # noqa: BLE001
            return True

    def _get_energy_precool_offset(self) -> float:
        """Operator-configured pre-cool offset (°F from target_temp_high).

        Defaults to DEFAULT_ENERGY_PRECOOL_OFFSET when EC not yet
        registered. The 72°F floor (SOLAR_BANK_FLOOR) still clamps the
        resulting setpoint (I3) — an absurd configured value cannot
        breach the floor.
        """
        try:
            from ..const import DOMAIN
            manager = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            energy = manager.coordinators.get("energy") if (
                manager is not None and hasattr(manager, "coordinators")
            ) else None
            if energy is None:
                return DEFAULT_ENERGY_PRECOOL_OFFSET
            return float(getattr(
                energy, "energy_precool_offset",
                DEFAULT_ENERGY_PRECOOL_OFFSET,
            ))
        except Exception:  # noqa: BLE001
            return DEFAULT_ENERGY_PRECOOL_OFFSET

    def _get_energy_precool_scope(self) -> str:
        """Operator-configured pre-cool scope.

        Returns one of ENERGY_PRECOOL_SCOPE_VALUES. Invalid or missing
        values fall back to DEFAULT_ENERGY_PRECOOL_SCOPE.
        """
        try:
            from ..const import DOMAIN
            manager = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            energy = manager.coordinators.get("energy") if (
                manager is not None and hasattr(manager, "coordinators")
            ) else None
            if energy is None:
                return DEFAULT_ENERGY_PRECOOL_SCOPE
            scope = getattr(
                energy, "energy_precool_scope",
                DEFAULT_ENERGY_PRECOOL_SCOPE,
            )
            if scope not in ENERGY_PRECOOL_SCOPE_VALUES:
                return DEFAULT_ENERGY_PRECOOL_SCOPE
            return scope
        except Exception:  # noqa: BLE001
            return DEFAULT_ENERGY_PRECOOL_SCOPE

    def _resolve_baseline_range(self, zone_id: str) -> tuple[float, float] | None:
        """Return the TRUE (baseline_low, baseline_high) for a zone.

        `zone.target_temp_high/low` are NOT a valid baseline: they refresh
        every cycle from LIVE climate state, so once banking has dispatched,
        those fields equal the BANKED values → writing them back is a no-op.

        CPR D3c (REV 3.2 R1 / REV 3.3 U3): the baseline is ALWAYS the
        configured (heat, cool) of the house-state target preset from
        `get_seasonal_setpoints` (CM entry.options with SEASONAL_DEFAULTS
        fallback, so a Heat Low always exists). The per-zone emitted-range
        map this used to prefer is retired — it could hold days-old pairs
        (S10's `cool - 7`, S13's pre-heat snapshot). Card
        HVAC-PRECOOL-RESTORE-HEAT-MINUS7-1: the low side is the configured
        Heat Low, never `cool - 7` (Bug Class #63).

        NB (pre-existing, out of scope): the fallback keys on the HOUSE
        target preset, not the zone's current preset; banking itself still
        ratchets toward SOLAR_BANK_FLOOR across cycles (reads the live
        target_temp_high).
        """
        coord = self._hvac_coord
        # Preset-resolved: configured (heat, cool) for the preset.
        try:
            house_state = getattr(coord, "_house_state", None) if coord else None
            target_preset = self._preset_manager.get_preset_for_house_state(house_state)
            if target_preset is None:
                return None
            # DPM-PER-ZONE-HEAT-1 E9: the ZONE baseline (per-zone pair, else
            # the house Seasonal Baseline) — (cool, heat), swapped below to
            # this helper's (heat, cool) ONCE (plan §3.5). Same PresetManager
            # as the coordinator's, so the house read is identical. A
            # coordinator without `zone_baseline` (unwired / a fake) keeps
            # today's house read.
            _zb = getattr(coord, "zone_baseline", None)
            baseline = _zb(zone_id, target_preset) if callable(_zb) else None
            if not (isinstance(baseline, tuple) and len(baseline) == 2):
                baseline = self._preset_manager.get_seasonal_setpoints(target_preset)
            if baseline is None:
                return None
            baseline_cool, baseline_heat = baseline
            # HVAC-PRECOOL-RESTORE-HEAT-MINUS7-1: return the CONFIGURED
            # Heat Low as the low side (target_temp_low on heat_cool IS the
            # heat setpoint). `get_seasonal_setpoints` already reads
            # per-preset CM entry.options with SEASONAL_DEFAULTS fallback,
            # so this can never be missing.
            return (float(baseline_heat), float(baseline_cool))
        except Exception:  # noqa: BLE001
            return None

    async def _release_banked_zones(
        self, zone_ids: set[str], *, trigger: str = "banking_release",
    ) -> None:
        """Release previously-banked zones by writing baseline setpoints back.

        HVAC W1/W2 finish: ``trigger`` names the borrow's end on its event
        row (the pre-arrival reconciliation passes ``pre_arrival_<reason>``);
        the preset emit keeps ``reason="banking_release"``.

        Called once on the cycle where the master banking gate flips OFF
        while zones are still mid-bank. Issues `climate.set_temperature`
        with the TRUE preset baseline (`_resolve_baseline_range`, the
        house-state preset's configured range), undoing the -3°F banking
        offset.

        Mirrors the suppress/unsuppress pattern in _execute_zone_pre_cool so
        the release write is not flagged as a manual override by the
        OverrideArrester. Failures are logged but do not raise — releasing
        N-1 zones is better than failing all N.
        """
        for zone_id in zone_ids:
            # HVAC W1/W2 finish D2b: a person ended this borrow
            # (human_interrupt) — pop the token, write NOTHING.
            _tok_d2b = getattr(self, "_banking_excursion_tokens", {}).get(zone_id)
            if _tok_d2b is not None and _tok_d2b.returned:
                self._banking_excursion_tokens.pop(zone_id, None)
                _LOGGER.info(
                    "HVAC: banking release on %s skipped — borrow already "
                    "ended (%s)", zone_id,
                    getattr(_tok_d2b._return_outcome, "trigger", None),
                )
                continue
            zone = self._zone_manager.zones.get(zone_id)
            if zone is None:
                # Fix-up 1 (D-L4): the zone was removed mid-borrow — close
                # its row now (nothing to write to) instead of leaving it to
                # `lease_expiry`.
                await self._close_banking_token_no_write(
                    zone_id, trigger, "s11_zone_removed",
                )
                continue
            # Fix-up 1 (D-L1): a person interrupted this zone — S11 never
            # writes over them (energy flip-off, orphan reconciliation and
            # the D3 pre-arrival end all route through here).
            if self._interrupt_latched(zone):
                await self._close_banking_token_no_write(
                    zone_id, "human_interrupt", "s11_skipped_person_latched",
                )
                continue
            baseline = self._resolve_baseline_range(zone_id)
            if baseline is None:
                _LOGGER.warning(
                    "HVAC: cannot release banked zone %s — no baseline "
                    "(preset baseline unavailable)", zone_id,
                )
                # Same D-L4 class: close the row (restore not attempted).
                await self._close_banking_token_no_write(
                    zone_id, trigger, "s11_no_baseline",
                )
                continue
            base_low, base_high = baseline
            # (CPR D3c: the post-guard pair was only stored for the retired
            # throttle map; the funnel applies the guards on the wire.)
            freeze_active = self._freeze_active()
            # ARREST-COMFORT-1 D-HIGH-1 fix-up: S11_release_banked — gate on
            # comfort_delay_active (True = DEFER; the funnel treats a True
            # gate as "defer this write"). N5: the SAME gate now covers the
            # preset write below, so a comfort-qualified manual is not
            # stomped by either half of the release.
            _s11_zid = zone_id
            def _s11_gate(z=_s11_zid) -> bool:
                if self._override_arrester is None:
                    return False
                try:
                    return bool(self._override_arrester.comfort_delay_active(z))
                except Exception:  # noqa: BLE001
                    return False
            # HVAC-W1-A F6: forward the banking token's excursion_id.
            _s11_bt = getattr(
                self, "_banking_excursion_tokens", {}
            ).get(zone_id)
            _s11_eid = _s11_bt.excursion_id if _s11_bt else None
            _s11_pre_preset = getattr(_s11_bt, "pre_preset", None) if _s11_bt else None
            # HVAC W1-B D2.4 (C1) — site 4 of 5 (S11): presets-only return.
            # A NAMED snapshot is restored by the preset pin alone; only a
            # HUMAN_MANUAL snapshot (`manual` / None / "") restores the raw
            # baseline setpoints (`human_manual_` reason prefix).
            from .hvac_strategy import strategy_for as _strategy_for  # noqa: PLC0415
            _s11_human_manual = _strategy_for(
                self.hass, zone.climate_entity,
            ).is_human_manual_snapshot(_s11_pre_preset)
            # N5 self-exclusion: `excursion_id_for` is the PURE read of the
            # live row. Our OWN banking row is not a foreign borrow; a
            # different live row on this zone (ours went stale and another
            # kind began) means the release must not stomp it.
            _s11_foreign: str | None = None
            try:
                from . import hvac_excursion as _ex_ro  # noqa: PLC0415
                _live_id = _ex_ro.excursion_id_for(zone_id)
                if _live_id is not None and _live_id != _s11_eid:
                    _s11_foreign = _live_id
            except Exception:  # noqa: BLE001
                _s11_foreign = None
            _release_ok = False
            _release_detail: str | None = None
            try:
                if _s11_foreign is not None:
                    _release_ok = False
                    _release_detail = f"s11_release_skipped_foreign_borrow:{_s11_foreign}"
                    _LOGGER.info(
                        "HVAC: banking release on %s skipped — foreign borrow "
                        "row live (%s)", zone.zone_name, _s11_foreign,
                    )
                elif _s11_human_manual:
                    if self._override_arrester:
                        self._override_arrester.suppress(zone.climate_entity, kind="temp")  # v5.36.2 H6: B1 completeness
                    _s11_written = _w1c_applied(await _w1c_strategy(self.hass, zone.climate_entity).set_setpoints(
                        self.hass,
                        zone.climate_entity,
                        target_temp_low=base_low,
                        target_temp_high=base_high,
                        freeze_active=freeze_active,
                        blocking=False,
                        gate=_s11_gate,
                        site="S11_release_banked",
                        zone_id=zone_id,
                        reason="human_manual_banking_release",
                        excursion_id=_s11_eid,
                        emit=emit_set_temperature,
                    ))
                    _release_ok = bool(_s11_written)
                    _release_detail = (
                        None if _release_ok
                        else "s11_release_deferred_comfort_grace"
                    )
                    if not _s11_written and self._override_arrester:
                        self._override_arrester.unsuppress(zone.climate_entity)
                else:
                    if self._override_arrester:
                        self._override_arrester.suppress(
                            zone.climate_entity, kind="preset",
                        )
                    _s11_preset_written = _w1c_applied(await _w1c_strategy(self.hass, zone.climate_entity).pin_preset(
                        self.hass,
                        zone.climate_entity,
                        _s11_pre_preset,
                        blocking=True,  # EXCURSION_RETURN_BLOCKING
                        gate=_s11_gate,
                        site="S11_release_banked_preset",
                        zone_id=zone_id,
                        reason="banking_release",
                        excursion_id=_s11_eid,
                        emit=emit_set_preset_mode,
                    ))
                    _release_ok = bool(_s11_preset_written)
                    _release_detail = (
                        None if _release_ok
                        else "s11_release_deferred_comfort_grace"
                    )
                    if not _s11_preset_written and self._override_arrester:
                        self._override_arrester.unsuppress(zone.climate_entity)
                if _release_ok:
                    _LOGGER.info(
                        "HVAC: Solar banking master OFF — released %s to baseline "
                        "(low=%.1f high=%.1f, via=%s)",
                        zone.zone_name, base_low, base_high,
                        "setpoints" if _s11_human_manual else "preset",
                    )
            except Exception as e:  # noqa: BLE001
                _LOGGER.error(
                    "HVAC: Failed to release banked zone %s: %s",
                    zone.climate_entity, e,
                )
                _release_ok = False
                _release_detail = f"s11_release_exception:{type(e).__name__}"

            # HVAC-GOVERNED-EXCURSION-1 D3 (row 10, S11 banking RETURN):
            # release the excursion row on every zone. restore_ok carries
            # the wire outcome; defer + exception + foreign-borrow paths
            # produce restore_ok=False + trigger_detail naming the reason.
            _bt = getattr(self, "_banking_excursion_tokens", {}).pop(
                zone_id, None,
            )
            if _bt is not None:
                try:
                    from . import hvac_excursion as _ex_mod  # noqa: PLC0415
                    await _ex_mod.return_excursion(
                        _bt, trigger=trigger,
                        restore_ok=_release_ok,
                        trigger_detail=_release_detail,
                    )
                except Exception as _rc:  # noqa: BLE001
                    _LOGGER.debug(
                        "banking release: return_excursion failed for %s: %s",
                        zone_id, _rc,
                    )

    async def _close_banking_token_no_write(
        self, zone_id: str, trigger: str, detail: str,
    ) -> None:
        """Pop the zone's banking token and close its row with NO wire write
        (restore_ok=None — policy did not attempt a restore). Never raises."""
        tok = getattr(self, "_banking_excursion_tokens", {}).pop(zone_id, None)
        if tok is None or tok.returned:
            return
        try:
            from . import hvac_excursion as _ex_c  # noqa: PLC0415
            await _ex_c.return_excursion(
                tok, trigger=trigger, restore_ok=None, trigger_detail=detail,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("banking token close failed for %s", zone_id, exc_info=True)

    async def async_end_pre_arrival_borrows(
        self,
        active_zones: set[str],
        reasons: dict[str, str] | None,
        window_s: float,
        zone_filter: set[str] | None = None,
    ) -> set[str]:
        """HVAC W1/W2 finish D3 — the single pre-arrival reconciliation.

        INV-B.2/3: every ``S12_pre_arrival`` borrow ends in the first full
        pass (or the first fast run scoped to its zone) that finds its zone
        out of the pre-arrival set, or finds the borrow ``window_s`` old —
        counted from the BORROW's own start, so repeated triggers can never
        stretch it to ``lease_expiry`` (M5). Walks ``_banking_excursion_tokens``
        (within ``zone_filter`` when given — M10: a fast run touches only its
        own zone):
          * token already returned (a person ended it)  -> popped, no write
            (by the D2b guard inside the release);
          * zone not in ``active_zones``                -> presets-only release,
            trigger ``pre_arrival_<reason or 'inactive'>``;
          * borrow age >= ``window_s``                  -> the same release,
            trigger ``pre_arrival_max_age``.
        Returns the zones ended
        by max age (the caller drops them from its pre-arrival set).
        """
        tokens = getattr(self, "_banking_excursion_tokens", None)
        if not tokens:
            return set()
        reasons = reasons or {}
        max_aged: set[str] = set()
        now_ts: float | None = None
        for zone_id, tok in list(tokens.items()):
            if zone_filter is not None and zone_id not in zone_filter:
                continue
            if getattr(tok, "caller_site", None) not in PRE_ARRIVAL_CALLER_SITES:
                continue
            # A token a person already ended (human_interrupt) needs no
            # special case: its zone left the set as `interrupted` in the
            # same pass, and the D2b guard in `_release_banked_zones` pops
            # it with no write.
            trig: str | None = None
            if zone_id not in active_zones:
                trig = f"pre_arrival_{reasons.get(zone_id) or 'inactive'}"
            else:
                if now_ts is None:
                    # Same clock as the token's `started_ts`.
                    from . import hvac_excursion as _ex_clk  # noqa: PLC0415
                    now_ts = _ex_clk._now()
                if now_ts - float(tok.started_ts) >= float(window_s):
                    trig = "pre_arrival_max_age"
                    max_aged.add(zone_id)
            if trig is None:
                continue
            await self._release_banked_zones(
                {zone_id}, trigger=trig,
            )
        return max_aged

    def _get_net_power(self) -> float:
        """Read real-time net power. Negative = exporting to grid.

        v4.2.29: Returns 0.0 when no net_power_entity is configured (e.g.,
        EC disabled or envoy validation failed). Solar banking decisions
        that require live net power are gated on the result and will skip.
        """
        if not self._net_power_entity:
            return 0.0
        entity = self.hass.states.get(self._net_power_entity)
        if entity is None or entity.state in ("unavailable", "unknown"):
            return 0.0
        try:
            return float(entity.state)
        except (ValueError, TypeError):
            return 0.0

    def _interrupt_latched(self, zone) -> bool:
        """HVAC W1/W2 finish D2e (ruling Q3): a person interrupted a borrow
        on this zone in its current manual episode. Never raises."""
        arr = self._override_arrester
        if arr is None:
            return False
        try:
            # Strictly True: an unwired / duck-typed arrester never latches.
            return arr.interrupt_latched(zone.climate_entity) is True
        except Exception:  # noqa: BLE001
            return False

    async def _execute_zone_pre_cool(
        self, zone, offset: float, reason: str, from_baseline: bool = False,
    ) -> str:
        """Pre-cool a single zone with offset from target_temp_high.

        Applies floor: never go below SOLAR_BANK_FLOOR or within MIN_DEADBAND
        of target_temp_low (Ecobee requires >= 2F deadband in auto mode).

        ``from_baseline`` (HVAC W1/W2 finish D4, pre-arrival): the offset is
        applied to the BASELINE cool setpoint (`_resolve_baseline_range`),
        not the live one; no baseline -> no write.

        Returns the leg outcome (HVAC-PRECOOL-STANDDOWN-WHEN-COOL-1): "began"
        when a write landed and the token is stored, "standdown" when the
        pre-arrival stand-down skipped it, otherwise a skip label. The energy
        caller ignores it.
        """
        # HVAC W1/W2 finish D2e (Q3): a person interrupted a borrow on this
        # zone — no pre-cool (energy OR pre-arrival) until it leaves manual.
        if self._interrupt_latched(zone):
            return "latched"
        # v4.7.8 D8: skip predictive pre-cool dispatch for paused zones.
        if (
            self._egress_manager is not None
            and self._egress_manager.is_paused(zone.zone_id)
        ):
            return "egress_paused"
        if zone.target_temp_high is None or zone.target_temp_low is None:
            return "no_targets"
        # HVAC-PRECOOL-STANDDOWN-WHEN-COOL-1 D3: the cool leg runs only when
        # the thermostat's live mode serves it. Unreadable mode -> fail OPEN
        # (today's write). Pre-arrival only; the energy caller is untouched.
        # Gated by the cool back-out (review A-L1): const False = today.
        if reason == "pre_arrival" and PRE_ARRIVAL_PRECOOL_STANDDOWN_ENABLED:
            _mode_c = getattr(zone, "hvac_mode", "") or ""
            if (
                _mode_c not in PRE_ARRIVAL_UNREADABLE_MODES
                and _mode_c not in PRE_ARRIVAL_LEG_MODES["cool"]
            ):
                self._note_prearrival_skip(
                    zone, "cool", "mode_excludes_cool", None, None,
                )
                return "mode_excludes_cool"

        if from_baseline:
            _base = self._resolve_baseline_range(zone.zone_id)
            if _base is None:
                _LOGGER.info(
                    "HVAC: pre-cool (%s) on %s skipped — no baseline",
                    reason, zone.zone_name,
                )
                return "no_baseline"
            banked_high = float(_base[1]) + offset  # offset is negative
        else:
            banked_high = zone.target_temp_high + offset  # offset is negative
        # v4.5.10: floor is now self._solar_bank_floor (configurable).
        effective_high = self._precool_effective_high(zone, banked_high)

        if effective_high >= zone.target_temp_high:
            return "setpoint_skip"  # Floor prevents any meaningful change

        # HVAC-PRECOOL-STANDDOWN-WHEN-COOL-1 D1: a pre-arrival pre-cool never
        # begins on a zone whose thermostat already reads at or below the
        # target (+ margin). Placed BEFORE `begin_excursion` so no orphan
        # row is created. T unreadable -> today's write (fail open). A stale
        # T during an outage compares as fresh (the write would buy nothing
        # either, review L2).
        if reason == "pre_arrival" and PRE_ARRIVAL_PRECOOL_STANDDOWN_ENABLED:
            _t_c = _num_or_none(getattr(zone, "current_temperature", None))
            if _t_c is None:
                self._note_prearrival_skip(
                    zone, "cool", "no_temp", None, effective_high,
                )
            elif _t_c <= effective_high + PRE_ARRIVAL_STANDDOWN_MARGIN_F:
                self._note_prearrival_skip(
                    zone, "cool", "cool_standdown", None, effective_high,
                    temp=_t_c,
                )
                return "standdown"

        # HVAC-GOVERNED-EXCURSION-1 D3 (row 11, S12 banking START):
        # Item-2 retrofit (2026-08-21): use the CM structurally. The
        # site-local _release_banking_on_incomplete_write helper is
        # removed — the CM is now the ONLY release path for early exits.
        from . import hvac_excursion as _ex_mod  # noqa: PLC0415
        _baseline_pair = self._resolve_baseline_range(zone.zone_id)
        # HVAC W1/W2 finish D3: a pre-arrival pre-cool begins with its own
        # caller_site so its lifetime can be ended by the D3 reconciliation
        # (the `climate_write` site stays S12_pre_cool).
        _s12_site = S12_PRE_ARRIVAL_SITE if reason == "pre_arrival" else "S12_pre_cool"
        _begin_raised = False
        try:
            _bt = await _ex_mod.begin_excursion(
                self.hass,
                zone_id=zone.zone_id,
                entity_id=zone.climate_entity,
                kind=_ex_mod.EXCURSION_KIND.BANKING,
                excursion_low=zone.target_temp_low,
                excursion_high=effective_high,
                duration_s=None,
                site=_s12_site,
                intended_mode="heat_cool",
            )
            # Snapshot override: use _resolve_baseline_range values so
            # the ratchet at :858-866 doesn't re-strand us on release.
            if _bt is not None and _baseline_pair is not None:
                _bt.pre_target_low, _bt.pre_target_high = _baseline_pair
        except Exception as _bk_exc:  # noqa: BLE001
            _LOGGER.debug(
                "banking: begin_excursion failed for %s: %s",
                zone.zone_id, _bk_exc,
            )
            _bt = None
            _begin_raised = True
        if not hasattr(self, "_banking_excursion_tokens"):
            self._banking_excursion_tokens = {}

        # HVAC W1/W2 finish D4b (INV-B.4): `begin_excursion` refused because
        # a row is live. Only this path's OWN row (same id AND same
        # caller_site) may be written over; any other borrow owns the zone.
        if _bt is None and not _begin_raised:
            try:
                _live_id = _ex_mod.excursion_id_for(zone.zone_id)
            except Exception:  # noqa: BLE001
                _live_id = None
            _own = self._banking_excursion_tokens.get(zone.zone_id)
            _is_own = (
                _own is not None and _live_id is not None
                and _own.excursion_id == _live_id
                and _own.caller_site == _s12_site
            )
            if _live_id is not None and not _is_own:
                _LOGGER.info(
                    "HVAC: pre-cool (%s) on %s skipped — another borrow owns "
                    "the zone (%s)", reason, zone.zone_name, _live_id,
                )
                return "foreign_borrow"

        # Suppress arrester
        if self._override_arrester:
            self._override_arrester.suppress(zone.climate_entity, kind="temp")  # v5.36.2 H6: B1 completeness

        async with _ex_mod.auto_release_on_incomplete(
            _bt, trigger="s12_banking_wire_failed",
        ) as _s12_guard:
            # HVAC W1/W2 finish M1 (INV-A.1): a person's change can land while
            # `begin_excursion` awaited its DB save — the token is then
            # already returned (or about to be: the latch is set in the same
            # callback that schedules the return). Write nothing.
            if (_bt is not None and _bt.returned) or self._interrupt_latched(zone):
                if self._override_arrester:
                    self._override_arrester.unsuppress(zone.climate_entity)
                # The arrester's scheduled `human_interrupt` return owns the
                # close of THIS row (it was the live row when the person
                # changed the thermostat) — the CM must not also close it
                # as a wire failure.
                _s12_guard.mark_committed()
                # Fix-up 3 (D2-1): the token was never stored, so the
                # interrupted-clear cannot see it — spend the arrival episode
                # here, or the next pass would begin a second pre-arrival.
                if reason == "pre_arrival":
                    _spend = getattr(self._hvac_coord, "_spend_pre_arrival_episode", None)
                    if _spend is not None:
                        try:
                            _spend(zone.zone_id)
                        except Exception:  # noqa: BLE001
                            _LOGGER.debug("pre-arrival spend failed", exc_info=True)
                _LOGGER.info(
                    "HVAC: pre-cool (%s) on %s dropped — a person interrupted "
                    "the borrow while it began", reason, zone.zone_name,
                )
                return "interrupted"
            try:
                # ARREST-COMFORT-1 D-HIGH-1 fix-up: S12_pre_cool — gate
                # on comfort_delay_active. Predictive pre-cool would
                # otherwise override a comfort-qualified manual mid-grace.
                _s12_zid = zone.zone_id
                def _s12_gate(z=_s12_zid) -> bool:
                    if self._override_arrester is None:
                        return False
                    try:
                        return bool(self._override_arrester.comfort_delay_active(z))
                    except Exception:  # noqa: BLE001
                        return False
                _s12_written = _w1c_applied(await _w1c_strategy(self.hass, zone.climate_entity).set_setpoints(
                    self.hass,
                    zone.climate_entity,
                    target_temp_low=zone.target_temp_low,
                    target_temp_high=effective_high,
                    freeze_active=self._freeze_active(),
                    blocking=False,
                    gate=_s12_gate,
                    site="S12_pre_cool",
                    zone_id=zone.zone_id,
                    reason=reason,
                    excursion_id=(_bt.excursion_id if _bt else None),
                    emit=emit_set_temperature,
                ))
                if not _s12_written:
                    if self._override_arrester:
                        self._override_arrester.unsuppress(zone.climate_entity)
                    # Defer: CM auto-releases (no mark_committed).
                    return "deferred"
                _LOGGER.info(
                    "HVAC: Zone %s pre-cool (%s): %.1f -> %.1f (offset=%.1f, floor=%.1f)",
                    zone.zone_name, reason,
                    zone.target_temp_high, effective_high, offset, self._precool_effective_high(zone, float("-inf")),
                )
                # Wire landed — commit the excursion + register token
                # so _release_banked_zones can find it later.
                _s12_guard.mark_committed()
                if _bt is not None:
                    self._banking_excursion_tokens[zone.zone_id] = _bt
                if reason == "pre_arrival":
                    self._precool_writes_today.increment()
                return "began"
            except Exception as e:
                _LOGGER.error("HVAC: Failed to pre-cool %s: %s",
                              zone.climate_entity, e)
                # CM auto-releases with trigger_detail =
                # "wire_exception:<type>".
        return "failed"

    def _note_prearrival_skip(
        self, zone, leg: str, reason: str,
        effective_low: float | None, effective_high: float | None,
        *, temp: Any = None,
    ) -> None:
        """Append one per-cycle pre-arrival leg skip (D4 display)."""
        if temp is None:
            temp = getattr(zone, "current_temperature", None)
        self._last_prearrival_skips.append({
            "zone": zone.zone_id,
            "leg": leg,
            "reason": reason,
            "T": temp,
            "effective_low": effective_low,
            "effective_high": effective_high,
            "margin": PRE_ARRIVAL_STANDDOWN_MARGIN_F,
            "hvac_mode": getattr(zone, "hvac_mode", "") or "",
        })

    async def _maybe_log_prearrival_standdown(
        self, zone, cool_out: str | None, heat_out: str | None,
    ) -> None:
        """D2 (rev 4, L1): one `pre_arrival_standdown` activity row per
        pre-arrival set membership, iff no leg began a borrow in this pass AND
        at least one leg reached its T compare and stood down. Every other
        leg outcome neither writes a row nor blocks one. Never raises."""
        zone_id = zone.zone_id
        if zone_id in self._standdown_logged:
            return
        outs = (cool_out, heat_out)
        if "began" in outs or "standdown" not in outs:
            return
        self._standdown_logged.add(zone_id)
        self._prearrival_standdowns_today.increment()
        mine = [s for s in self._last_prearrival_skips if s.get("zone") == zone_id]
        eff_low = next((s["effective_low"] for s in reversed(mine)
                        if s.get("effective_low") is not None), None)
        eff_high = next((s["effective_high"] for s in reversed(mine)
                         if s.get("effective_high") is not None), None)
        details = {
            "zone": zone_id,
            "legs": {"cool": cool_out, "heat": heat_out},
            "T": getattr(zone, "current_temperature", None),
            "effective_low": eff_low,
            "effective_high": eff_high,
            "margin": PRE_ARRIVAL_STANDDOWN_MARGIN_F,
            "hvac_mode": getattr(zone, "hvac_mode", "") or "",
        }
        _LOGGER.info(
            "HVAC: pre-arrival on %s stood down — T %s inside the band "
            "(low %s, high %s)", zone.zone_name, details["T"], eff_low, eff_high,
        )
        try:
            from ..const import DOMAIN  # noqa: PLC0415
            act = self.hass.data.get(DOMAIN, {}).get("activity_logger")
            if act is not None:
                await act.log(
                    coordinator="hvac",
                    action="pre_arrival_standdown",
                    description=(
                        f"Pre-arrival stood down on {zone.zone_name}: "
                        f"T {details['T']} inside {eff_low}-{eff_high}"
                    ),
                    zone=zone_id,
                    importance="notable",
                    details=details,
                )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("pre_arrival_standdown row failed", exc_info=True)

    def _precool_effective_high(self, zone, banked_high: float) -> float:
        """The pre-cool target: ``banked_high`` floored at the solar-bank
        floor and the live low + MIN_DEADBAND. ONE derivation, read by the
        cool leg's write and the heat leg's band (review A-L2)."""
        floor = max(
            self._solar_bank_floor, float(zone.target_temp_low) + MIN_DEADBAND,
        )
        return max(float(banked_high), floor)

    def _zone_has_borrow_to_release(self, zone_id: str) -> bool:
        """D1b rule (+ fix-up D-M1, D-L1): True when a release on this zone
        has something to return — a banking token, an UNRETURNED energy
        pre-heat token, or a live excursion row. Otherwise
        `_release_banked_zones` would write the raw baseline over whatever a
        person set."""
        if zone_id in (getattr(self, "_banking_excursion_tokens", {}) or {}):
            return True
        _pht = (getattr(self, "_preheat_excursion_tokens", {}) or {}).get(zone_id)
        if _pht is not None and not getattr(_pht, "returned", False):
            return True
        from . import hvac_excursion as _ex_r  # noqa: PLC0415
        return bool(_ex_r.is_borrow_active(zone_id))

    def _live_mode_and_temp(self, zone) -> tuple[str, float | None]:
        """Live ``(hvac_mode, current_temperature)`` of the zone's climate
        entity (review D-L2). An unreadable entity returns its state
        (`unavailable` / `unknown`) and T None. A missing entity or a failed
        read falls back to ZoneState (as `_climate_unreadable` treats it as
        readable)."""
        try:
            st = self.hass.states.get(zone.climate_entity)
        except Exception:  # noqa: BLE001
            st = None
        if st is None or not isinstance(getattr(st, "state", None), str):
            return (
                getattr(zone, "hvac_mode", "") or "",
                _num_or_none(getattr(zone, "current_temperature", None)),
            )
        if st.state in HVAC_CLIMATE_UNREADABLE_STATES:
            return st.state, None
        attrs = getattr(st, "attributes", None) or {}
        return st.state, _num_or_none(attrs.get("current_temperature"))

    async def _execute_zone_pre_heat_arrival(self, zone) -> str:
        """HVAC-PRECOOL-STANDDOWN-WHEN-COOL-1 D2: arrival PRE-HEAT.

        The heat leg of a pre-arrival: the pre-cool's lifecycle with the other
        leg written (BANKING kind, ``caller_site`` S13_pre_arrival, one write
        from the baseline, ended by the pre-arrival end path, presets-only
        return). NOT ``_execute_pre_heat`` (the energy pre-heat: live-low base,
        timer return, every occupied zone).

        effective_low = min(base_heat + PRE_ARRIVAL_PREHEAT_OFFSET_F,
        base_cool (the arrival preset's own cool), live high - MIN_DEADBAND).
        Fails CLOSED: unreadable mode or T -> no write (there is no legacy heat
        write to fall back to). Returns the leg outcome ("began" / "standdown"
        / a skip label).
        """
        if self._interrupt_latched(zone):
            return "latched"
        if (
            self._egress_manager is not None
            and self._egress_manager.is_paused(zone.zone_id)
        ):
            return "egress_paused"
        if zone.target_temp_high is None or zone.target_temp_low is None:
            return "no_targets"
        # D3 (review M3): heat_cool only; unreadable -> closed. Fix-up
        # (D-L2): read the LIVE entity, as `_climate_unreadable` does —
        # ZoneState keeps its last readable values through an outage.
        _mode, _t_live = self._live_mode_and_temp(zone)
        if _mode in PRE_ARRIVAL_UNREADABLE_MODES:
            self._note_prearrival_skip(zone, "heat", "mode_unreadable", None, None)
            return "mode_unreadable"
        if _mode not in PRE_ARRIVAL_LEG_MODES["heat"]:
            self._note_prearrival_skip(zone, "heat", "mode_excludes_heat", None, None)
            return "mode_excludes_heat"
        _base = self._resolve_baseline_range(zone.zone_id)
        if _base is None:
            _LOGGER.info(
                "HVAC: pre-heat (pre_arrival) on %s skipped — no baseline",
                zone.zone_name,
            )
            self._note_prearrival_skip(zone, "heat", "no_baseline", None, None)
            return "no_baseline"
        base_heat, base_cool = float(_base[0]), float(_base[1])
        effective_low = min(
            base_heat + PRE_ARRIVAL_PREHEAT_OFFSET_F,
            base_cool,
            float(zone.target_temp_high) - MIN_DEADBAND,
        )
        # The cool leg's target, computed as `_execute_zone_pre_cool` does
        # for a pre-arrival (baseline cool + offset, floored).
        effective_high = self._precool_effective_high(
            zone, base_cool + PRE_ARRIVAL_PRECOOL_OFFSET_F,
        )
        if effective_low > effective_high:
            # Inverted band (rev 4, M2): the heat leg yields.
            self._note_prearrival_skip(
                zone, "heat", "band_inverted", effective_low, effective_high,
            )
            if zone.zone_id not in self._band_inverted_logged:
                self._band_inverted_logged.add(zone.zone_id)
                _LOGGER.info(
                    "HVAC: pre-heat (pre_arrival) on %s skipped — band inverted "
                    "(heat target %.1f above cool target %.1f)",
                    zone.zone_name, effective_low, effective_high,
                )
            return "band_inverted"
        if effective_low <= zone.target_temp_low:
            return "setpoint_skip"  # nothing to raise
        _t = _t_live
        if _t is None:
            self._note_prearrival_skip(
                zone, "heat", "no_temp", effective_low, effective_high,
            )
            return "no_temp"
        if _t > effective_high + PRE_ARRIVAL_STANDDOWN_MARGIN_F:
            # Fix-up (A-M1): above the band is NOT a stand-down — the cool
            # leg owns it (deferred / failed / back-out off). No row.
            self._note_prearrival_skip(
                zone, "heat", "above_band", effective_low, effective_high,
                temp=_t,
            )
            return "above_band"
        if _t >= effective_low - PRE_ARRIVAL_STANDDOWN_MARGIN_F:
            self._note_prearrival_skip(
                zone, "heat", "heat_standdown", effective_low, effective_high,
                temp=_t,
            )
            return "standdown"

        from . import hvac_excursion as _ex_mod  # noqa: PLC0415
        _begin_raised = False
        try:
            _bt = await _ex_mod.begin_excursion(
                self.hass,
                zone_id=zone.zone_id,
                entity_id=zone.climate_entity,
                kind=_ex_mod.EXCURSION_KIND.BANKING,
                excursion_low=effective_low,
                excursion_high=zone.target_temp_high,
                duration_s=None,
                site=S13_PRE_ARRIVAL_SITE,
                intended_mode="heat_cool",
            )
            if _bt is not None:
                _bt.pre_target_low, _bt.pre_target_high = base_heat, base_cool
        except Exception as _bk_exc:  # noqa: BLE001
            _LOGGER.debug(
                "pre-arrival heat: begin_excursion failed for %s: %s",
                zone.zone_id, _bk_exc,
            )
            _bt = None
            _begin_raised = True
        if not hasattr(self, "_banking_excursion_tokens"):
            self._banking_excursion_tokens = {}

        # D4b (W3): only this path's OWN row may be written over.
        if _bt is None and not _begin_raised:
            try:
                _live_id = _ex_mod.excursion_id_for(zone.zone_id)
            except Exception:  # noqa: BLE001
                _live_id = None
            _own = self._banking_excursion_tokens.get(zone.zone_id)
            _is_own = (
                _own is not None and _live_id is not None
                and _own.excursion_id == _live_id
                and _own.caller_site == S13_PRE_ARRIVAL_SITE
            )
            if _live_id is not None and not _is_own:
                _LOGGER.info(
                    "HVAC: pre-heat (pre_arrival) on %s skipped — another "
                    "borrow owns the zone (%s)", zone.zone_name, _live_id,
                )
                return "foreign_borrow"

        if self._override_arrester:
            self._override_arrester.suppress(zone.climate_entity, kind="temp")

        async with _ex_mod.auto_release_on_incomplete(
            _bt, trigger="s13_prearrival_wire_failed",
        ) as _guard:
            # W4 (M1): a person's change landed while begin awaited.
            if (_bt is not None and _bt.returned) or self._interrupt_latched(zone):
                if self._override_arrester:
                    self._override_arrester.unsuppress(zone.climate_entity)
                _guard.mark_committed()
                _spend = getattr(self._hvac_coord, "_spend_pre_arrival_episode", None)
                if _spend is not None:
                    try:
                        _spend(zone.zone_id)
                    except Exception:  # noqa: BLE001
                        _LOGGER.debug("pre-arrival spend failed", exc_info=True)
                _LOGGER.info(
                    "HVAC: pre-heat (pre_arrival) on %s dropped — a person "
                    "interrupted the borrow while it began", zone.zone_name,
                )
                return "interrupted"
            try:
                _zid = zone.zone_id

                def _gate(z=_zid) -> bool:
                    if self._override_arrester is None:
                        return False
                    try:
                        return bool(self._override_arrester.comfort_delay_active(z))
                    except Exception:  # noqa: BLE001
                        return False
                _written = _w1c_applied(await _w1c_strategy(self.hass, zone.climate_entity).set_setpoints(
                    self.hass,
                    zone.climate_entity,
                    target_temp_low=effective_low,
                    target_temp_high=zone.target_temp_high,
                    freeze_active=self._freeze_active(),
                    blocking=False,
                    gate=_gate,
                    site="S13_pre_heat",
                    zone_id=zone.zone_id,
                    reason="pre_arrival",
                    excursion_id=(_bt.excursion_id if _bt else None),
                    emit=emit_set_temperature,
                ))
                if not _written:
                    if self._override_arrester:
                        self._override_arrester.unsuppress(zone.climate_entity)
                    # Defer: CM auto-releases (no mark_committed).
                    return "deferred"
                _LOGGER.info(
                    "HVAC: Zone %s pre-heat (pre_arrival): low %.1f -> %.1f "
                    "(T %.1f)", zone.zone_name, zone.target_temp_low,
                    effective_low, _t,
                )
                _guard.mark_committed()
                if _bt is not None:
                    self._banking_excursion_tokens[zone.zone_id] = _bt
                self._preheat_writes_today.increment()
                return "began"
            except Exception as e:  # noqa: BLE001
                _LOGGER.error("HVAC: Failed to pre-heat %s: %s",
                              zone.climate_entity, e)
        return "failed"

    async def _activate_zone_fans(self, zone) -> None:
        """Turn on zone fans for comfort bridge during pre-arrival.

        Only activates fans in rooms where the temperature is at or above
        the zone cooling setpoint. Skips rooms with unknown temperature
        (safe default: don't activate without data).
        """
        from ..const import CONF_FANS, CONF_ENTRY_TYPE, CONF_ROOM_NAME, DOMAIN, ENTRY_TYPE_ROOM

        setpoint_high = zone.target_temp_high

        for room_name in zone.rooms:
            coordinator = self._get_room_coordinator(room_name)
            if coordinator is None:
                continue
            # ROOM-OVERRIDE-SWITCH-FORGOTTEN-1 (F4a): a paused room
            # (Automation switch off / Manual Mode on) gets no pre-arrival fan.
            from ..const import room_automation_paused  # noqa: PLC0415
            if room_automation_paused(coordinator):
                self._last_fan_skipped_rooms.append({
                    "room": room_name,
                    "temp": None,
                    "setpoint": setpoint_high,
                    "reason": "room_paused",
                })
                _LOGGER.info(
                    "HVAC: Pre-arrival fan skipped %s (room paused)", room_name,
                )
                continue
            config = {**coordinator.config_entry.data, **coordinator.config_entry.options}
            fans = config.get(CONF_FANS, [])
            if not fans:
                continue
            # HVAC Batch D site G7: the room does not hand its fans to the
            # HVAC tier (Fan Mode not "Follow thermostat") — pre-arrival
            # never turns its fans on.
            from .hvac_fans import hvac_tier_owns_room_fans as _owns  # noqa: PLC0415
            _fc = getattr(
                getattr(self, "_hvac_coord", None), "_fan_controller", None,
            )
            if not _owns(_fc, room_name, config):
                self._last_fan_skipped_rooms.append({
                    "room": room_name,
                    "temp": None,
                    "setpoint": setpoint_high,
                    "reason": "not_hvac_managed",
                })
                _LOGGER.info(
                    "HVAC: Pre-arrival fan skipped %s (fans not HVAC-managed)",
                    room_name,
                )
                continue

            # Get room temperature from zone conditions
            room_temp = None
            for rc in zone.room_conditions:
                if rc.room_name == room_name:
                    room_temp = rc.temperature
                    break

            # Skip when we lack temperature data to make a decision
            if setpoint_high is None or room_temp is None:
                self._last_fan_skipped_rooms.append({
                    "room": room_name,
                    "temp": round(room_temp, 1) if room_temp is not None else None,
                    "setpoint": setpoint_high,
                    "reason": "no_data",
                })
                _LOGGER.info(
                    "HVAC: Pre-arrival fan skipped %s (temp=%s, setpoint=%s — insufficient data)",
                    room_name, room_temp, setpoint_high,
                )
                continue

            # Skip rooms already below cooling setpoint
            if room_temp < setpoint_high:
                self._last_fan_skipped_rooms.append({
                    "room": room_name,
                    "temp": round(room_temp, 1),
                    "setpoint": setpoint_high,
                    "reason": "below_setpoint",
                })
                _LOGGER.info(
                    "HVAC: Pre-arrival fan skipped %s (%.1f°F < %.1f°F setpoint)",
                    room_name, room_temp, setpoint_high,
                )
                continue

            # FAN-LAYER-1 Session 3 (2026-08-10): pre-arrival ON
            # consults FanPolicyOracle (W12 per PLAN §7.4). DEFER under
            # a live manual-OFF cooldown — the operator turned the fan
            # off recently and the cool-down window is unexpired;
            # pre-arrival should not fight that until expiry. When
            # DEFER-ed, add `reason="manual_off_cooldown"` to the
            # skipped-rooms diagnostic so the operator can see WHY the
            # pre-arrival activation was suppressed.
            from ..const import DOMAIN, FAN_TRIGGER_HVAC_PREARRIVAL_ON
            from .fan_policy_oracle import FanDecisionSnapshot

            oracle = self.hass.data.get(DOMAIN, {}).get("fan_oracle")

            # Activate fans — track whether at least one succeeded
            any_succeeded = False
            deferred_by_cooldown = False
            for fan_entity in fans:
                domain = fan_entity.split(".")[0]
                state = self.hass.states.get(fan_entity)
                if state and state.state != "on":
                    if oracle is not None:
                        # A-MED-4 fix-up (2026-08-11): drop dead ``hasattr(self, "hass")``
                        # guard (the predictor always has hass) and thread the
                        # real house_state from the wired HVAC coordinator.
                        _hvac_coord = getattr(self, "_hvac_coord", None)
                        _house_state = getattr(
                            _hvac_coord, "_house_state", "unknown",
                        ) if _hvac_coord is not None else "unknown"
                        snap = FanDecisionSnapshot(
                            now=dt_util.now(),
                            sleep_state="unknown",
                            sleep_axis=None,
                            house_state=_house_state or "unknown",
                            is_hvac_managing=True,
                            entities=(fan_entity,),
                            observed_any_on=False,
                        )
                        try:
                            async with oracle.actuate(
                                room_name, FAN_TRIGGER_HVAC_PREARRIVAL_ON,
                                snap, direction="on",
                            ) as verdict:
                                if verdict.is_allow:
                                    try:
                                        await self.hass.services.async_call(
                                            domain, "turn_on",
                                            {"entity_id": fan_entity},
                                            blocking=False,
                                        )
                                        any_succeeded = True
                                    except Exception:  # noqa: BLE001
                                        _LOGGER.warning(
                                            "HVAC: Pre-arrival fan service "
                                            "call failed for %s", fan_entity,
                                        )
                                elif verdict.is_defer and verdict.reason == "manual_off_cooldown":
                                    deferred_by_cooldown = True
                                    _LOGGER.info(
                                        "HVAC: Pre-arrival fan %s deferred "
                                        "under manual-OFF cooldown "
                                        "(FAN-LAYER-1)", fan_entity,
                                    )
                        except Exception:  # noqa: BLE001 — never break pre-arrival
                            _LOGGER.warning(
                                "HVAC: pre-arrival oracle wrap failed for %s — "
                                "emitting directly", fan_entity, exc_info=True,
                            )
                            try:
                                await self.hass.services.async_call(
                                    domain, "turn_on",
                                    {"entity_id": fan_entity},
                                    blocking=False,
                                )
                                any_succeeded = True
                            except Exception:  # noqa: BLE001
                                _LOGGER.warning(
                                    "HVAC: Pre-arrival fan service call failed for %s",
                                    fan_entity,
                                )
                    else:
                        # Oracle not wired — pre-Session-1 fallback.
                        try:
                            await self.hass.services.async_call(
                                domain, "turn_on",
                                {"entity_id": fan_entity}, blocking=False,
                            )
                            any_succeeded = True
                        except Exception:  # noqa: BLE001
                            _LOGGER.warning(
                                "HVAC: Pre-arrival fan service call failed for %s",
                                fan_entity,
                            )
                else:
                    any_succeeded = True  # Already on counts as success
            if deferred_by_cooldown and not any_succeeded:
                self._last_fan_skipped_rooms.append({
                    "room": room_name,
                    "temp": round(room_temp, 1),
                    "setpoint": setpoint_high,
                    "reason": "manual_off_cooldown",
                })

            if any_succeeded:
                self._last_fan_activation_rooms.append(room_name)
                _LOGGER.info(
                    "HVAC: Pre-arrival fan activated %s (%.1f°F >= %.1f°F setpoint)",
                    room_name, room_temp, setpoint_high,
                )

        _LOGGER.info(
            "HVAC: Pre-arrival fans for zone %s: activated=%s, skipped=%s",
            zone.zone_name,
            self._last_fan_activation_rooms,
            [s["room"] for s in self._last_fan_skipped_rooms],
        )

    def _get_room_coordinator(self, room_name: str):
        """Get room coordinator by room name."""
        from ..const import CONF_ENTRY_TYPE, CONF_ROOM_NAME, DOMAIN, ENTRY_TYPE_ROOM

        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_ROOM:
                continue
            if entry.data.get(CONF_ROOM_NAME) == room_name:
                return self.hass.data.get(DOMAIN, {}).get(entry.entry_id)
        return None

    async def _execute_pre_heat(self) -> None:
        """Raise heating setpoints to pre-heat before on-peak."""
        # snapshot: zones dict may be pruned by _handle_zm_zones_updated mid-await
        for zone in list(self._zone_manager.zones.values()):
            # v4.7.8 D8: skip predictive pre-heat dispatch for paused zones.
            if (
                self._egress_manager is not None
                and self._egress_manager.is_paused(zone.zone_id)
            ):
                continue
            # HVAC-ZONE-CONDITIONING-DEMAND-1 §2a row 9: SWAP pre-heat gate.
            _f9 = getattr(zone, "any_room_hvac_occupied", None)
            if _f9 is None:
                _f9 = getattr(zone, "any_room_occupied", True)
            if not _f9:
                continue
            if zone.target_temp_high is None or zone.target_temp_low is None:
                continue
            # HVAC W1/W2 finish D2e (Q3): no pre-heat over a person's
            # interrupt until the zone leaves manual.
            if self._interrupt_latched(zone):
                continue

            pre_heat_temp = zone.target_temp_low + 2  # Raise by 2F from current

            # HVAC-GOVERNED-EXCURSION-1 D3 (row 12, S13 PREHEAT START):
            # A-CRIT-2 (2026-08-21) - begin_excursion MUST run BEFORE
            # the emit; Item-2 (2026-08-21) - wire write MUST run
            # inside auto_release_on_incomplete.
            from . import hvac_excursion as _ex_mod
            _now = dt_util.now()
            _target = _now.replace(
                hour=OFF_PEAK_END_HOUR, minute=0,
                second=0, microsecond=0,
            )
            if _target <= _now:
                from datetime import timedelta
                _target = _target + timedelta(days=1)
            _dur = int((_target - _now).total_seconds())
            try:
                _pt = await _ex_mod.begin_excursion(
                    self.hass,
                    zone_id=zone.zone_id,
                    entity_id=zone.climate_entity,
                    kind=_ex_mod.EXCURSION_KIND.PREHEAT,
                    excursion_low=pre_heat_temp,
                    excursion_high=zone.target_temp_high,
                    duration_s=_dur,
                    site="S13_pre_heat",
                    intended_mode="heat_cool",
                )
            except Exception as _phe:
                _LOGGER.debug(
                    "preheat: begin_excursion failed for %s: %s",
                    zone.zone_id, _phe,
                )
                _pt = None
                _s13_begin_raised = True
            else:
                _s13_begin_raised = False
            if not hasattr(self, "_preheat_excursion_tokens"):
                self._preheat_excursion_tokens = {}
            if not hasattr(self, "_preheat_return_timers"):
                self._preheat_return_timers = {}

            # HVAC W1/W2 finish D4b at S13 (M2, INV-B.4): a refused begin
            # means another borrow owns the zone — unless it is this path's
            # own pre-heat row. Never write an un-returned pre-heat low over
            # a live compromise / nudge / pre-cool.
            if _pt is None and not _s13_begin_raised:
                try:
                    _s13_live = _ex_mod.excursion_id_for(zone.zone_id)
                except Exception:  # noqa: BLE001
                    _s13_live = None
                _s13_own = self._preheat_excursion_tokens.get(zone.zone_id)
                if _s13_live is not None and not (
                    _s13_own is not None
                    and _s13_own.excursion_id == _s13_live
                    and _s13_own.caller_site == "S13_pre_heat"
                ):
                    _LOGGER.info(
                        "HVAC Pre-heat on %s skipped — another borrow owns the "
                        "zone (%s)", zone.zone_name, _s13_live,
                    )
                    continue

            if self._override_arrester:
                self._override_arrester.suppress(zone.climate_entity, kind="temp")

            async with _ex_mod.auto_release_on_incomplete(
                _pt, trigger="s13_preheat_wire_failed",
            ) as _s13_guard:
                # HVAC W1/W2 finish M1 (INV-A.1): a person interrupted while
                # begin awaited — no write, no return timer; the arrester's
                # scheduled `human_interrupt` return closes the row.
                if (_pt is not None and _pt.returned) or self._interrupt_latched(zone):
                    if self._override_arrester:
                        self._override_arrester.unsuppress(zone.climate_entity)
                    _s13_guard.mark_committed()
                    continue
                try:
                    _s13_zid = zone.zone_id
                    def _s13_gate(z=_s13_zid) -> bool:
                        if self._override_arrester is None:
                            return False
                        try:
                            return bool(self._override_arrester.comfort_delay_active(z))
                        except Exception:
                            return False
                    _s13_written = _w1c_applied(await _w1c_strategy(self.hass, zone.climate_entity).set_setpoints(
                        self.hass,
                        zone.climate_entity,
                        target_temp_low=pre_heat_temp,
                        target_temp_high=zone.target_temp_high,
                        freeze_active=self._freeze_active(),
                        blocking=False,
                        gate=_s13_gate,
                        site="S13_pre_heat",
                        zone_id=zone.zone_id,
                        reason="pre_heat",
                        excursion_id=(_pt.excursion_id if _pt else None),
                        emit=emit_set_temperature,
                    ))
                    if not _s13_written:
                        if self._override_arrester:
                            self._override_arrester.unsuppress(zone.climate_entity)
                        continue
                    _LOGGER.info(
                        "HVAC Pre-heat: %s set to %.0fF (was %.0fF)",
                        zone.zone_name, pre_heat_temp, zone.target_temp_low,
                    )
                    _s13_guard.mark_committed()
                    if _pt is not None:
                        self._preheat_excursion_tokens[zone.zone_id] = _pt
                        self._pre_conditioning_zones.add(zone.zone_id)
                        @callback
                        def _fire(_now_cb, _zid=zone.zone_id):
                            self.hass.async_create_task(
                                self._return_preheat(_zid)
                            )
                        _unsub = async_call_later(self.hass, _dur, _fire)
                        self._preheat_return_timers[zone.zone_id] = _unsub
                except Exception as e:
                    _LOGGER.error("HVAC Pre-heat failed on %s: %s",
                                  zone.climate_entity, e)

    async def _return_preheat(self, zone_id: str) -> None:
        """HVAC-GOVERNED-EXCURSION-1 D3 (row 12, S13 PREHEAT RETURN).

        Fires at OFF_PEAK_END_HOUR. Restores the pre-heat zone's low
        setpoint to the snapshot, updates the DPM throttle map to the
        restored pair, drops the zone from _pre_conditioning_zones, and
        releases the excursion lease.
        """
        # B-HIGH-4 fix: pop the scheduled-timer handle at the same time
        # so a manual call (test / operator button) also removes the
        # future callback — no double-fire.
        _unsub = getattr(self, "_preheat_return_timers", {}).pop(zone_id, None)
        if _unsub is not None:
            try:
                _unsub()
            except Exception:  # noqa: BLE001
                pass
        tok = getattr(self, "_preheat_excursion_tokens", {}).pop(
            zone_id, None,
        )
        if tok is None:
            return
        # HVAC W1/W2 finish D2b: a person ended this borrow (human_interrupt)
        # — the owner pops its token and writes NOTHING.
        if tok.returned:
            self._pre_conditioning_zones.discard(zone_id)
            _LOGGER.info(
                "preheat return on %s skipped — borrow already ended (%s)",
                zone_id, getattr(tok._return_outcome, "trigger", None),
            )
            return
        zone = self._zone_manager.zones.get(zone_id)
        if zone is not None:
            # HVAC W1-B D2.4 (C1) — site 5 of 5 (S13), N5 restructure:
            # the NAMED snapshot preset is the SOLE restore (it carries its
            # own setpoints); the raw setpoint write runs ONLY for a
            # HUMAN_MANUAL snapshot (`manual` / None / ""), with the
            # `human_manual_` reason prefix. CPR D3c: no throttle map is
            # written (the map is retired).
            from .hvac_strategy import strategy_for as _strategy_for  # noqa: PLC0415
            _s13_human_manual = _strategy_for(
                self.hass, zone.climate_entity,
            ).is_human_manual_snapshot(tok.pre_preset)
            _s13_landed = False
            try:
                if _s13_human_manual:
                    if tok.pre_target_low is not None and tok.pre_target_high is not None:
                        if self._override_arrester:
                            self._override_arrester.suppress(zone.climate_entity, kind="temp")
                        _s13_landed = _w1c_applied(await _w1c_strategy(self.hass, zone.climate_entity).set_setpoints(
                            self.hass,
                            zone.climate_entity,
                            target_temp_low=tok.pre_target_low,
                            target_temp_high=tok.pre_target_high,
                            freeze_active=self._freeze_active(),
                            blocking=True,  # EXCURSION_RETURN_BLOCKING
                            site="S13_preheat_return",
                            zone_id=zone_id,
                            reason="human_manual_preheat_boundary",
                            excursion_id=(tok.excursion_id if tok else None),
                            emit=emit_set_temperature,
                        ))
                else:
                    if self._override_arrester:
                        self._override_arrester.suppress(
                            zone.climate_entity, kind="preset",
                        )
                    _s13_landed = _w1c_applied(await _w1c_strategy(self.hass, zone.climate_entity).pin_preset(
                        self.hass,
                        zone.climate_entity,
                        tok.pre_preset,
                        blocking=True,  # EXCURSION_RETURN_BLOCKING
                        site="S13_preheat_return_preset",
                        zone_id=zone_id,
                        reason="preheat_boundary",
                        excursion_id=(tok.excursion_id if tok else None),
                        emit=emit_set_preset_mode,
                    ))
            except Exception as _rex:  # noqa: BLE001
                _LOGGER.warning(
                    "preheat return: emit failed for %s: %s",
                    zone_id, _rex,
                )
        self._pre_conditioning_zones.discard(zone_id)
        try:
            from . import hvac_excursion as _ex_mod  # noqa: PLC0415
            await _ex_mod.return_excursion(tok, trigger="preheat_boundary")
        except Exception as _re:  # noqa: BLE001
            _LOGGER.debug(
                "preheat return_excursion failed for %s: %s",
                zone_id, _re,
            )

    async def async_cancel_all_preheat_timers(self) -> None:
        """Cancel every outstanding preheat return timer.

        B-HIGH-4 fix teardown hook: an ``async_call_later`` handle whose
        ``_dur`` reaches ~24h will otherwise fire against a torn-down
        coordinator after unload/reload and issue a real climate write.
        Callers: coordinator teardown / options reload. Idempotent —
        cancels only; does NOT return the excursions (a torn-down
        coordinator has nothing to restore to).
        """
        timers = getattr(self, "_preheat_return_timers", {})
        for zid, unsub in list(timers.items()):
            try:
                if callable(unsub):
                    unsub()
            except Exception:  # noqa: BLE001
                pass
        if timers:
            timers.clear()

    def _store_daily_outcome(self) -> None:
        """Store daily outcome measurement."""
        satisfaction = (
            (self._in_band_checks / self._total_checks * 100)
            if self._total_checks > 0
            else 100.0
        )
        total_overrides = sum(
            z.override_count_today for z in self._zone_manager.zones.values()
        )
        total_resets = sum(
            z.ac_reset_count_today for z in self._zone_manager.zones.values()
        )
        self._last_outcome = HVACOutcome(
            date=self._last_outcome_date,
            zone_satisfaction_pct=round(satisfaction, 1),
            total_overrides=total_overrides,
            total_ac_resets=total_resets,
            energy_mode_minutes=dict(self._energy_mode_minutes),
            pre_cool_triggered=self._pre_cool_triggered_today,
            pre_heat_triggered=self._pre_heat_triggered_today,
        )
        _LOGGER.info(
            "HVAC Daily Outcome: satisfaction=%.1f%%, overrides=%d, resets=%d",
            satisfaction, total_overrides, total_resets,
        )

    def _get_outdoor_temp(self) -> float | None:
        """Read outdoor temperature."""
        if not self._outdoor_temp_entity:
            return None
        state = self.hass.states.get(self._outdoor_temp_entity)
        if state is None or state.state in ("unavailable", "unknown"):
            return None
        try:
            return float(state.state)
        except (ValueError, TypeError):
            return None

    # =========================================================================
    # Public accessors for sensors
    # =========================================================================

    @property
    def pre_cool_likelihood(self) -> int:
        """Return pre-cool likelihood percentage."""
        return self._pre_cool_likelihood

    @property
    def comfort_violation_risk(self) -> str:
        """Return comfort violation risk level."""
        return self._comfort_violation_risk

    @property
    def pre_cool_active(self) -> bool:
        """Return whether pre-cooling is active."""
        return self._pre_cool_active

    @property
    def pre_cool_skip_reason(self) -> str:
        """Reason Path A pre-cool did NOT fire last eval ('' if firing)."""
        return self._pre_cool_skip_reason

    @property
    def pre_heat_active(self) -> bool:
        """Return whether pre-heating is active."""
        return self._pre_heat_active

    def get_zone_demand(self, zone_id: str) -> str:
        """Return demand level for a zone."""
        return self._zone_demand.get(zone_id, "unknown")

    def get_prediction_attrs(self) -> dict[str, Any]:
        """Return prediction attributes for sensor."""
        return {
            "pre_cool_likelihood": self._pre_cool_likelihood,
            "comfort_violation_risk": self._comfort_violation_risk,
            "pre_cool_active": self._pre_cool_active,
            "pre_heat_active": self._pre_heat_active,
            "pre_cool_triggered_today": self._pre_cool_triggered_today,
            "pre_heat_triggered_today": self._pre_heat_triggered_today,
            "zone_demand": dict(self._zone_demand),
        }

    def get_intent_attrs(self) -> dict[str, Any]:
        """Return D4 intent enrichment attributes for the pre-cool likelihood sensor.

        v4.6.9 D4: Adds reasoning context (forecast peak, TOU anchor, solar
        intent, prior-day baseline) to the existing pre-cool likelihood sensor.

        PWA contract guards:
        - All numeric attrs: float or None. Never "—" / "N/A" / "" strings.
        - Timestamps: ISO 8601 UTC strings, or None. Never naive datetime.
        - solar_intent / anchor_period: str or None.
        - Flat dict only. No nested objects.

        Bug-class prevention:
        - #8:  isinstance guards on forecast dict and list
        - #11: all timestamps UTC via dt_util.now().astimezone(UTC).isoformat()
        - #14: energy coordinator re-read at call time (not cached on self)
        - #29: null-forecast branch fully covered
        - #37: stable attribute shape — all 6 keys always present
        """
        from datetime import timezone

        from ..const import DOMAIN

        # Re-read at call time (Bug Class #14 — no stale cache).
        manager = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
        energy = manager.coordinators.get("energy") if manager is not None else None

        # --- Forecast peak outside temp and time ---
        forecast_peak_outside_f: float | None = None
        forecast_peak_time_iso: str | None = None

        if energy is not None:
            try:
                cached_high = energy._cached_forecast_high
                if cached_high is not None:
                    forecast_peak_outside_f = float(cached_high)
                    # Derive the forecast peak time from today's TOU peak start
                    # hour (PEAK_HOUR_START = 14 / 2PM).  We anchor to midnight
                    # of today in local time, then convert to UTC ISO.
                    # Bug Class #11: result is always UTC-aware.
                    now = dt_util.now()
                    peak_local = now.replace(
                        hour=PEAK_HOUR_START,
                        minute=0,
                        second=0,
                        microsecond=0,
                    )
                    forecast_peak_time_iso = (
                        peak_local.astimezone(timezone.utc).isoformat()
                    )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("get_intent_attrs: failed to read forecast from EC")

        # --- TOU anchor period + minutes until it starts ---
        anchor_period: str | None = None
        anchor_starts_in_minutes: int | None = None

        if energy is not None:
            try:
                from datetime import timedelta

                tou = energy.tou_engine
                transition = tou.get_next_transition()
                _tou_now = dt_util.now()
                # Bug Class #8: guard the transition dict
                if isinstance(transition, dict):
                    next_period = transition.get("next_period")
                    hours_until = transition.get("hours_until")
                    # EC leftovers D4: rank the NEXT period in the season at
                    # the transition instant (the wrap branch of
                    # get_next_transition uses the next day's season).
                    try:
                        _next_when = (
                            _tou_now + timedelta(hours=float(hours_until))
                            if hours_until is not None else None
                        )
                    except (TypeError, ValueError):
                        _next_when = None
                    if above_bottom_rate(
                        tou, season_at(tou, _next_when), next_period,
                    ):
                        anchor_period = next_period
                        if hours_until is not None:
                            anchor_starts_in_minutes = int(
                                round(float(hours_until) * 60)
                            )
                    elif next_period == "off_peak":
                        # Currently in a peak window — anchor to the current period
                        try:
                            current = tou.get_current_period()
                            if above_bottom_rate(
                                tou, season_at(tou, _tou_now), current,
                            ):
                                anchor_period = current
                                anchor_starts_in_minutes = 0
                        except Exception:  # noqa: BLE001
                            pass
            except Exception:  # noqa: BLE001
                _LOGGER.debug("get_intent_attrs: failed to read TOU anchor from EC")

        # --- Solar intent ---
        # Derived from EC battery strategy phase and mode.
        # Mapping:
        #   arbitrage_phase == "charge"     → harvest (charging from grid/solar)
        #   arbitrage_phase == "discharge"  → export (discharging to house/grid)
        #   mode == "self_consumption"      → passthrough (balancing in place)
        #   anything else                   → unknown
        solar_intent: str | None = None

        if energy is not None:
            try:
                batt = energy.battery_status
                if isinstance(batt, dict):
                    phase = batt.get("arbitrage_phase", "n/a")
                    mode = batt.get("mode", "unknown")
                    if phase in ("charge", "attain"):
                        # Cycle EC/HC reboot pickup: ATTAIN is also a
                        # grid-charging phase (peak-buffer catch-up on a
                        # good-day-with-eaten-solar). Bug Class #22 — new
                        # enum value must be reflected in every consumer
                        # that string-matches on arbitrage_phase.
                        solar_intent = "harvest"
                    elif phase == "discharge":
                        solar_intent = "export"
                    elif mode == "self_consumption":
                        solar_intent = "passthrough"
                    else:
                        solar_intent = "unknown"
            except Exception:  # noqa: BLE001
                _LOGGER.debug("get_intent_attrs: failed to read battery strategy from EC")

        # --- Prior-day baseline ---
        # TODO(v4.7.x): no prior-day outdoor-temp tracking exists in the codebase.
        # Emit null until a historical baseline store is introduced.
        prior_day_at_this_hour_f: float | None = None

        _LOGGER.debug(
            "HVAC intent attrs: forecast_peak=%.1f anchor=%s solar_intent=%s",
            forecast_peak_outside_f or 0.0,
            anchor_period,
            solar_intent,
        )

        return {
            "forecast_peak_outside_f": forecast_peak_outside_f,
            "forecast_peak_time_iso": forecast_peak_time_iso,
            "anchor_period": anchor_period,
            "anchor_starts_in_minutes": anchor_starts_in_minutes,
            "solar_intent": solar_intent,
            "prior_day_at_this_hour_f": prior_day_at_this_hour_f,
        }

    def get_outcome_attrs(self) -> dict[str, Any]:
        """Return daily outcome for sensor."""
        if self._last_outcome is None:
            satisfaction = (
                (self._in_band_checks / self._total_checks * 100)
                if self._total_checks > 0
                else 100.0
            )
            return {
                "zone_satisfaction_pct": round(satisfaction, 1),
                "total_checks_today": self._total_checks,
                "in_band_checks_today": self._in_band_checks,
                "energy_mode_minutes": dict(self._energy_mode_minutes),
            }
        return {
            "date": self._last_outcome.date,
            "zone_satisfaction_pct": self._last_outcome.zone_satisfaction_pct,
            "total_overrides": self._last_outcome.total_overrides,
            "total_ac_resets": self._last_outcome.total_ac_resets,
            "energy_mode_minutes": self._last_outcome.energy_mode_minutes,
            "pre_cool_triggered": self._last_outcome.pre_cool_triggered,
            "pre_heat_triggered": self._last_outcome.pre_heat_triggered,
        }
