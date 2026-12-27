"""Battery strategy for Energy Coordinator.

Reads battery SOC, solar production, and grid state from Enphase entities.
Determines optimal battery storage mode based on TOU period and conditions.

v4.5.0 (Battery Strategy Redesign):
    Off-peak is now a four-phase state machine when arbitrage is enabled
    AND the next-high-rate-window day is forecast poor/very_poor:
        WAIT → CHARGE → HOLD → DISCHARGE
    Drain targets remain the fallback path when arbitrage is disabled or
    forecast is excellent/good/moderate/unknown. Reserve_level is a
    *discharge floor*, never a charge ceiling — solar can still charge
    above target during HOLD.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .energy_const import (
    ARBITRAGE_GUARD_CONSECUTIVE_TRIPS_TO_LOCK,
    ARBITRAGE_RTE,
    BATTERY_CAPACITY_KWH,
    BUFFER_NEED_DEADBAND_PCT,
    BUFFER_NEED_FORECAST_MAX_AGE_S,
    BUFFER_NEED_PREDAWN_LATEST_START_HOUR,
    BUFFER_NEED_SEASONS,
    FORECAST_PERIOD_MIX_MIN_DAYS,
    BATTERY_MODE_BACKUP,
    BATTERY_MODE_SELF_CONSUMPTION,
    BLIND_RESPECT_MANUAL_LOWER,
    DEFAULT_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
    DEFAULT_ARBITRAGE_SOC_TARGET,
    DEFAULT_ENERGY_BUFFER_NEED_ENABLED,
    DEFAULT_ENERGY_BUFFER_NEED_MARGIN,
    DEFAULT_ENERGY_PREPEAK_PRESERVE_ENABLED,
    DEFAULT_CHARGE_FROM_GRID_ENTITY,
    DEFAULT_GRID_ENABLED_ENTITY,
    DEFAULT_NET_POWER_MAX_AGE_S,
    DEFAULT_OFFPEAK_DRAIN_EXCELLENT,
    DEFAULT_OFFPEAK_DRAIN_GOOD,
    DEFAULT_OFFPEAK_DRAIN_MODERATE,
    DEFAULT_OFFPEAK_DRAIN_POOR,
    DEFAULT_OFFPEAK_DRAIN_VERY_POOR,
    DEFAULT_OFFPEAK_DRAIN_UNKNOWN,
    DEFAULT_PEAK_BUFFER_TARGET,
    DEFAULT_RESERVE_SOC,
    DEFAULT_RESERVE_SOC_ENTITY,
    DEFAULT_SOLCAST_REMAINING_ENTITY,
    DEFAULT_SOLCAST_TODAY_ENTITY,
    DEFAULT_SOLCAST_TOMORROW_ENTITY,
    DEFAULT_STORAGE_MODE_ENTITY,
    DEFAULT_STORM_CHARGE_THRESHOLD,
    DEFAULT_WEATHER_ENTITY,
    INCLEMENT_BLIND_FULL_HOLD_FLOOR_PCT,
    INCLEMENT_PREONSET_FLOOR_PCT,
    MAX_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
    NWS_ALERTS_STALE_S,
    MIN_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
    R7_USE_UNIFIED_PROJECTOR,
    SOLAR_DAY_THRESHOLDS,
    SOLAR_MONTHLY_THRESHOLDS,
)
from .energy_projector import EnergyProjector


# ============================================================================
# ENVOY-PRODUCTION-STALE-1 (Rev 5, clean-core fix-up 3) — shared power-read
# staleness helper.
# ----------------------------------------------------------------------------
# `_state_age_s` is the single "how old is this HA state's report?" primitive
# used by BatteryStrategy._read_fresh_* wrappers (D2-A SOC, D3 solar, D4-D
# battery_power) AND by CostTracker._get_net_power (D4-E) AND by the D-OBS
# observability sensor.
#
# `net_power_w` is deliberately NOT re-gated (Tier-3 MED-2): the arbitrage /
# breaker path must read net_power exactly as develop does; billing does its
# own freshness check via this helper.
#
# None-classification contract — ONE STORY across all consumers:
#   `_state_age_s` returns None when the state is missing, both stamps are
#   absent, or the resolved stamp is naive. Callers interpret None as
#   "age unknown / cannot classify" and route it as PASS-THROUGH (they do
#   NOT gate on unknown-age). The staleness gate only fires on a MEASURED
#   age exceeding the threshold. The D-OBS sensor classifies such a state
#   as `missing` (an observability signal) but never as `stale`.
#
# Rationale: HA production stamps are tz-aware UTC and effectively never
# naive/missing, so pass-through is safe. In-suite test harnesses that
# construct naive-stamped MockState still exercise the fresh path. The
# CF-8 anti-pattern preserved: never stamp a naive stamp with an assumed
# tz — return None instead. Negative ages clamp to 0.0 (mirrors :1149).
# ============================================================================


def _state_age_s(state, *, stamp: str = "last_reported"):
    """Return the age in seconds of ``state`` measured against ``stamp``.

    Falls back to ``last_updated`` if the chosen stamp is absent (older HA
    cores). Returns ``None`` when age cannot be determined: missing state,
    both stamps absent, or the resolved stamp is naive (CF-8: naive stamps
    are NOT re-tagged as UTC). Callers treat ``None`` as unknown-age →
    pass-through (no gate). Negative ages clamp to 0.0.
    """
    if state is None:
        return None
    try:
        from homeassistant.util import dt as dt_util
        ts = getattr(state, stamp, None)
        if ts is None:
            ts = getattr(state, "last_updated", None)
        if ts is None:
            return None
        if getattr(ts, "tzinfo", None) is None:
            return None
        return max(0.0, (dt_util.utcnow() - ts).total_seconds())
    except Exception:  # noqa: BLE001
        return None


# EC-DEGRADED-DATA-POLICY-1 Phase 1 — the SOC resolver tiers that count as
# TRUSTED data. Everything else (`cloud_fallback`, `none`, and every
# `fallback_*_reject` tag) is untrusted: protective holds are not loosened
# (D2a), grid charge is withheld on `cloud_fallback` (D3), and the operator
# is paged before a higher-rate boundary (D4).
SOC_TRUSTED_TIERS: frozenset[str] = frozenset({"envoy", "lkg", "stream"})


def soc_tier_trusted(tier: Any) -> bool:
    """True iff the resolver tier tag ``tier`` is a trusted SOC source."""
    return isinstance(tier, str) and tier in SOC_TRUSTED_TIERS



# ============================================================================
# SOC LKG envelope — REUSABLE PRIMITIVE (see PLANNING_ec_blind_window_evse_guard.md D5)
# ----------------------------------------------------------------------------
# Bounded-uncertainty SOC estimate for consumers that must reason about the
# battery when the primary/cloud SOC tiers are all dead. The envelope widens
# a Last-Known-Good SOC reading by ± max_power * Δt / capacity * 100 per
# elapsed second, capped at [0, 100]. NOT EVSE-specific: the operator has
# flagged this as a primitive other coordinators (HVAC, load-shed, arbitrage
# floor arithmetic) will adopt. Do NOT entangle with EVSE-specific policy —
# consumers make their own decisions from the (lower, upper) tuple.
# ============================================================================


class SOCEnvelope:
    """Widen a Last-Known-Good SOC by battery-physics limits over elapsed time.

    Pure computation — no HA / no I/O. Consumers pass in `lkg`, `age_s`, and
    the physics constants; get back `(lower, upper)` in %-SOC or None when
    the LKG is stale beyond the caller's max-age cap.

    Attributes:
        capacity_kwh: usable battery capacity in kWh (physics constant).
        max_charge_kw: max sustained charge rate in kW.
        max_discharge_kw: max sustained discharge rate in kW.

    Usage:
        env = SOCEnvelope(capacity_kwh, max_charge_kw, max_discharge_kw)
        bounds = env.compute(lkg_soc, age_s, max_age_s)
        if bounds is not None:
            lo, hi = bounds
            # consumer decides: lo >= threshold? proceed; else pause.
    """

    def __init__(
        self,
        capacity_kwh: float,
        max_charge_kw: float,
        max_discharge_kw: float,
    ) -> None:
        # Guard against 0/negative capacity — would divide by zero.
        if capacity_kwh <= 0:
            raise ValueError(f"capacity_kwh must be > 0, got {capacity_kwh!r}")
        self.capacity_kwh = float(capacity_kwh)
        self.max_charge_kw = float(max(0.0, max_charge_kw))
        self.max_discharge_kw = float(max(0.0, max_discharge_kw))

    def compute(
        self,
        lkg_soc: float | None,
        age_s: float | None,
        max_age_s: float,
    ) -> tuple[float, float] | None:
        """Return (lower_pp, upper_pp) SOC envelope, or None if unusable.

        - lkg_soc None or age_s None → None (no LKG to widen).
        - age_s > max_age_s → None (envelope so wide it's useless).
        - age_s <= 0 → collapses to the LKG point (fresh reading).
        - Bounds are clamped to [0, 100].

        LKG wave 1 D1: this method is a THIN SHIM over the generic
        ``LkgValue.envelope`` primitive. The physics/tier math lives in
        ``energy_const.soc_bounds`` and is load-bearing here (mutating
        ``LkgValue.envelope`` or the lower-bound math in ``soc_bounds``
        breaks the guard suite's envelope tests). The class definition
        stays in this module — the guard suite's C-HIGH-1 shim asserts
        ``SOCEnvelope.__module__`` is exactly this module.
        """
        if lkg_soc is None or age_s is None:
            return None
        try:
            age = float(age_s)
        except (TypeError, ValueError):
            return None
        cap_max_age = float(max_age_s)
        # Preserve the shipped boundary: age == max_age_s returned a
        # bounded pair (only strict > was None). soc_bounds treats
        # `age >= max_age_s` as expired, so widen the cap by one epsilon
        # below and let the tier translation be the SINGLE expiry
        # authority (C-MED-1 fix-up: the local `age > cap_max_age`
        # pre-check was redundant dead defense — the expired-tier
        # translation at the bottom of this method now handles it).
        if age < 0:
            age = 0.0
        try:
            v = float(lkg_soc)
        except (TypeError, ValueError):
            return None
        # Delegate to the generic primitive. Synthesize a (at, now) pair
        # such that (now - at).total_seconds() == age.
        from datetime import datetime, timedelta, timezone
        from ..lkg import LkgValue
        from .energy_const import soc_bounds

        now = datetime(2000, 1, 1, tzinfo=timezone.utc)
        at = now - timedelta(seconds=age)
        # Route through soc_bounds with a slightly-widened max_age so the
        # boundary (age == max_age_s) still returns bounded — matches shipped.
        bf = soc_bounds(
            self.capacity_kwh,
            self.max_charge_kw,
            self.max_discharge_kw,
            cap_max_age + 1e-6,
        )
        lv = LkgValue(value=v, at=at, source="soc", bounds_fn=bf)
        lo, hi, tier = lv.envelope(now)
        if tier == "expired":
            return None
        return (lo, hi)

# v4.5.0 D1: arbitrage phase names. Single source of truth — used by the
# state matrix routing in determine_mode(), the sensor `arbitrage_phase`
# attribute (D6), and the D4 EV mutual-exclusion logic (which gates on
# `phase == ARBITRAGE_PHASE_CHARGE`).
ARBITRAGE_PHASE_WAIT = "wait"
ARBITRAGE_PHASE_CHARGE = "charge"
ARBITRAGE_PHASE_HOLD = "hold"
ARBITRAGE_PHASE_DISCHARGE = "discharge"
ARBITRAGE_PHASE_NA = "n/a"
# Cycle EC/HC reboot pickup: peak-buffer attainability branch. Distinct
# from CHARGE so the sensor + downstream consumers can tell "forecast-class
# arbitrage CHARGE" apart from "good-day catch-up because solar got eaten
# by house/EV loads". Per operator decision 2026-06-12, EVSE coordination
# is OUT of scope for v1 — `attain` must NOT pause EVSE (see energy.py
# arbitrage_charging gate, which stays `== CHARGE` only).
ARBITRAGE_PHASE_ATTAIN = "attain"
# v5.17.2 (Bug Class #55): observability phase surfaced when the off_peak
# drain-target fallback runs because the arbitrage_solar_attainability
# ladder benignly closed the gate at rung_0 / rung_1. The prior "n/a" in
# this case read as "arbitrage broken" — this phase names the ladder's
# benign close. Actions/reserve emission unchanged; display only.
ARBITRAGE_PHASE_SOLAR_ATTAIN = "solar_attain"

# Cycle EC/HC reboot pickup: trailing-window length (decision cycles) used
# to smooth the observed net charge rate for the attainability projection.
# K=3 at 5-min cadence = 15 minutes of smoothing — long enough to filter
# tick-level noise, short enough that an EV finishing or a cloud lifting
# is reflected in the projection within ~2 cycles.
ATTAIN_RATE_WINDOW_TICKS = 3

# Fix-up pass (Reviews A-CRIT-1 / A-HIGH-2 / B-HIGH-1/3 / C-HIGH-1):
# attainability redesign — latch, solar-informed entry, floor, peak handoff.
#
# SOLAR_CAPTURE_FACTOR: fraction of Solcast remaining-day kWh forecast we
# expect to actually capture into the battery before the high-rate
# boundary. Conservative constant (operator-ratified 2026-06-12) — captures
# uncertainty in how much remaining-day forecast lands in the pre-boundary
# window vs. after, plus how much is consumed by house/EV loads vs. stored.
# Unavailable/stale Solcast → treat surplus as 0 (fail toward charging —
# buffer matters more than a wasted cheap charge).
SOLAR_CAPTURE_FACTOR = 0.5
# Minimum minutes-to-boundary required to ENTER attain. Below this we
# decline (charge_from_grid actuation lag ~35 min per addendum — entering
# with <30m can't deliver meaningful charge before the boundary). Latched
# attain CONTINUES below this floor; only ENTRY is gated.
ATTAIN_MIN_REMAINING_MIN = 30
# Lead minutes before a PEAK boundary at which a latched attain commands
# its turn-off / handoff so the Enphase cloud write lands before peak.
# Operator-ratified ("as long as turn off can cycle in 15m before peak").
ATTAIN_PEAK_HANDOFF_LEAD_MIN = 15

# arbitrage_solar_attainability_ladder constants.
#
# Symmetric 3% / 3% hysteresis on BOTH boundaries (rung-0 gate, rung-0↔rung-1
# transition). Entry requires projection ≥ target + ENTRY_HYSTERESIS_PCT;
# exit requires projection < target - EXIT_HYSTERESIS_PCT. Together this
# yields a 6-pt dead-band that absorbs typical Solcast tick-to-tick wobble
# without making the suppression sticky on real shortfalls.
ARB_LADDER_ENTRY_HYSTERESIS_PCT = 3.0
ARB_LADDER_EXIT_HYSTERESIS_PCT = 3.0
# Below this expected-solar-surplus floor (%/h), rung-1 is meaningless —
# pausing the EVs doesn't redirect any solar to the battery (night, deep
# overcast, just after sunset). Caller short-circuits straight to rung-2.
ARB_LADDER_SOLAR_NEGLIGIBLE_PCT_PER_H = 0.5
# Default assumed battery usable capacity (kWh) for the rung-1 EV-load → %/h
# conversion when the live battery_capacity entity is unavailable.
#
# Fix-up A-HIGH-1 / C-MED-1: reuse the canonical site fallback
# (BATTERY_TOTAL_CAPACITY_KWH_FALLBACK = 40.0 in energy_forecast.py:27)
# — the install is an 8-Encharge pack ≈ 40 kWh. The previous 13.5 kWh
# value (one Encharge unit) over-counted EV-load %/h by ~3x for a 14 kW
# EV (~104 %/h vs the real ~35 %/h), making rung-1 fire too eagerly AND
# inflating the snapshotted `assumed_ev_pct` so the counterfactual exit
# stuck longer than physics says. The "fail toward charging" rationale
# was backwards: rung-1 SUPPRESSES grid charge and PAUSES EVs, so
# over-firing it harms (not helps) the EVs. Imported lazily to avoid a
# cross-module import at module load.
from .energy_forecast import (  # noqa: E402
    BATTERY_TOTAL_CAPACITY_KWH_FALLBACK as _BATTERY_TOTAL_CAPACITY_KWH_FALLBACK,
)
ARB_LADDER_DEFAULT_BATTERY_KWH = _BATTERY_TOTAL_CAPACITY_KWH_FALLBACK

_LOGGER = logging.getLogger(__name__)

# R2 zero-fire trip-wire (build 2 part A): `window_forecast_source` values
# that mean "the buffer-need forecast was unavailable". A classification
# set, not a tunable (rung 1). `forecast_other_window` is NOT included: the
# brief names exactly these three.
BUFFER_NEED_TRIPWIRE_SOURCES: frozenset[str] = frozenset({
    "forecast_missing", "forecast_insufficient_history", "forecast_stale",
})


def _coerce_int_or_default(value: Any, default: int) -> int:
    """int(value) with a default fallback on malformed (non-numeric) input.

    C-4 — stored options can be hand-edited / migrated to a non-numeric type;
    a raise here would degrade the whole inclement decision to allow_discharge
    and silently disable holds. Fall back to the default instead.
    """
    if value is None:
        return int(default)
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def _nudge_value(target: int) -> int:
    """EC reserve oracle phase 2 D2 — the same-value-drop bypass value.

    ``target + step`` below 100, ``target - step`` at 100 (C9: rests at 99,
    operator Q2). Pure; emits nothing."""
    from . import energy_const as _ec  # noqa: PLC0415
    step = int(_ec.RESERVE_SAME_VALUE_NUDGE_STEP_PCT)
    t = int(target)
    return max(0, min(100, t + step if t < 100 else t - step))


def ledger_anchor_moves(battery: Any, old: Any, new: Any, keys: tuple) -> bool:
    """EC reserve oracle phase 2 (HIGH-2 rounds 2-3) — the ONE rule for
    whether a commanded-ledger stamp ``old -> new`` moves
    `_last_reserve_level_at` (the pending-watchdog episode anchor).

    Hidden (no move) only for the plain/nudge alternation of ONE desire:
    ``old`` and ``new`` are both in {d, _nudge_value(d)} for a key d AND the
    desires in force when the anchor was last set (`_ledger_anchor_desires`)
    equal the current ``keys``. A real 1-point desire move (50 -> 49 with
    desire 49, 99 -> 100 with desire 100) therefore re-anchors. When the
    anchor moves, the current keys are recorded (RAM-only; None after a
    restart = no hiding until the next anchor)."""
    if old == new:
        return False
    keys = tuple(keys)
    hidden = False
    if getattr(battery, "_ledger_anchor_desires", None) == keys:
        for d in keys:
            if d is None:
                continue
            try:
                pair = {int(d), _nudge_value(int(d))}
                if int(old) in pair and int(new) in pair:
                    hidden = True
                    break
            except (TypeError, ValueError):
                continue
    if not hidden:
        try:
            battery._ledger_anchor_desires = keys
        except Exception:  # noqa: BLE001
            pass
    return not hidden


def _reserve_emit_value(battery: Any, target: Any, cloud: float | None) -> Any:
    """EC reserve oracle phase 2 D2 — the value to emit for a send of
    ``target`` (shared by `_reserve_action` rules T/L and
    `force_redispatch`).

    ``_nudge_value(target)`` iff the switch is on and either (a) the cloud
    state already shows ``target`` or (b) the last LANDED request already
    equals ``target`` — in both cases `enphase_ev`'s same-value early
    return would drop a plain write. Otherwise ``target`` unchanged."""
    from . import energy_const as _ec  # noqa: PLC0415
    if not _ec.RESERVE_SAME_VALUE_NUDGE_ENABLED:
        return target
    tol = float(_ec.RESERVE_SAME_VALUE_TOLERANCE_PCT)
    last_ok = getattr(battery, "_reserve_last_ok_value", None)
    # Fix-up D-MED-2 (trigger b'): the last ATTEMPT was this target and it
    # did not raise — e.g. the CM path's DEFERRED (outcome unseen) send,
    # which never stamps the landed stamp.
    att = getattr(battery, "_reserve_last_attempt_value", None)
    att_ok = att is not None and not getattr(
        battery, "_reserve_last_attempt_failed", False,
    )
    if (
        (cloud is not None and abs(cloud - target) < tol)
        or (last_ok is not None and abs(last_ok - target) < tol)
        or (att_ok and abs(att - target) < tol)
    ):
        return _nudge_value(target)
    return target


def compose_release_floor(battery, tou_period):
    """Compose the (release_floor, is_offpeak) tuple for a battery-drain call.

    EV dead-band fix-up (Fix 5 — extract for test authority; Fix 1 — source
    from the emitter's actual park; Fix 2 — off_peak gating).

    - **Off_peak** — release floor F = max(static reserve_soc, current park
      floor). `current_park_floor()` returns the emitter's last commanded
      reserve (captures inclement partial_hold + arbitrage/attain parks),
      falling back to the drain-target accessor pre-first-emit, then to the
      static reserve. This is the single line the mutation-anchored EV/plug
      call-site tests neuter to prove the composition is load-bearing.
    - **Not off_peak** — return the STATIC reserve_soc; drain-release semantics
      revert to pre-fix (release only at static reserve+2). The pool-side
      release-side sticky is also disabled by `is_offpeak=False`. Rationale:
      during peak/mid_peak the battery legitimately discharges below F and
      the drain pause is the only backstop against pulling an EV onto the
      battery when `_ev_tou_enabled=False`.

    Returns:
        (release_floor: int | None, is_offpeak: bool)
    """
    static_reserve = getattr(battery, "reserve_soc", None)
    is_offpeak = (tou_period == "off_peak")
    if not is_offpeak:
        return (static_reserve, False)
    try:
        park = battery.current_park_floor()
    except Exception:  # noqa: BLE001
        park = None
    if park is None:
        try:
            park = battery.current_offpeak_drain_target()
        except Exception:  # noqa: BLE001
            park = None
    if static_reserve is not None and park is not None:
        return (max(int(static_reserve), int(park)), True)
    if park is not None:
        return (int(park), True)
    return (static_reserve, True)


class BatteryStrategy:
    """Determines battery mode and actions based on TOU period and system state."""

    # WIGTON-EVSE-EVIQO-1 D1: pushed by EnergyCoordinator._apply_charger_only_profile.
    # Class default = a battery is configured (pre-cycle behaviour).
    _battery_configured: bool = True

    def __init__(
        self,
        hass: HomeAssistant,
        reserve_soc: int = DEFAULT_RESERVE_SOC,
        entity_config: dict[str, str] | None = None,
        solar_classification_mode: str = "automatic",
        custom_solar_thresholds: dict[str, float] | None = None,
        offpeak_drain_targets: dict[str, int] | None = None,
        arbitrage_enabled: bool = False,
        arbitrage_soc_target: int = DEFAULT_ARBITRAGE_SOC_TARGET,
        peak_buffer_target: int | None = None,
        arbitrage_charge_lead_time_min: int = DEFAULT_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
        arbitrage_grid_import_guard_kw: float | None = None,
        arbitrage_grid_import_guard_enabled: bool = False,
        tou_engine: Any = None,
        multi_day_horizon_enabled: bool = False,
        solcast_day_3_entity: str | None = None,
        stream_max_age_s: int | None = None,
    ) -> None:
        """Initialize battery strategy.

        v4.5.0 D1 added:
            peak_buffer_target — replaces arbitrage_soc_target as the
                runtime knob for "stop charging at this SOC". Defaults to
                arbitrage_soc_target for migration ergonomics; D2 finalizes
                the rename in entity/coord call sites.
            arbitrage_charge_lead_time_min — minutes before next high-rate
                transition that the charge window opens. Live-tunable via
                D2's number-box entity. Hard-clamped to
                [MIN_…, MAX_…] in the setter.
            tou_engine — TOURateEngine reference for D8 charge-window math.
                Optional so older test paths and unit tests can construct
                BatteryStrategy without one (falls back to "n/a" phase).
            multi_day_horizon_enabled / solcast_day_3_entity — D3.

        Drain targets (Phase A) remain unchanged from v4.3.4 — they are
        the canonical fallback whenever arbitrage_enabled=False or
        target_day_class ∉ (poor, very_poor). State matrix in plan is
        authoritative.
        """
        self.hass = hass
        self.reserve_soc = reserve_soc
        self._entities = entity_config or {}
        # EC-SOURCE-FAILOVER D1.2 — per-house stream max age (rung-2 option
        # `energy_stream_battery_soc_max_age_s`). None = use the rung-1
        # DEFAULT_SOC_STREAM_MAX_AGE_S. Typed attr, NOT the entity map.
        self._stream_max_age_s: int | None = stream_max_age_s
        self._last_mode: str | None = None
        self._last_reason: str = ""
        # EV dead-band fix-up (A-HIGH-1 / B-H3 / D-HIGH-2). Persist the last
        # commanded reserve_level threaded through `_result()`. This is the
        # AUTHORITATIVE floor the battery is parking at RIGHT NOW — it captures
        # inclement partial_hold clamps (max(drain_target, effective_reserve)
        # at :3145-3146 / :3165-3166) AND arbitrage/attain `peak_buffer_target`
        # parks. The parallel `current_offpeak_drain_target()` accessor only
        # mirrors the drain-target fallback path and is BLIND to those higher
        # parks, so exposing the emitter's actual last emission is the correct
        # release-floor source. None until the emitter has run once (boot).
        self._last_reserve_level: int | None = None
        # Fix 1 (A-HIGH-1/B-HIGH-1): the pre-overlay STRATEGY-DESIRED reserve.
        # Retained as a separate ledger so consumers that need the raw
        # strategy value (e.g. release-floor auditing, diagnostics) can
        # read it without racing the overlay writer. `_last_reserve_level`
        # is the SINGLE-WRITER-PER-TICK effective ledger (post-overlay,
        # post-max()): written by `_apply_evse_battery_hold` (energy.py)
        # when the overlay raises the emitted value AND by the dispatch
        # tap (`_tap_write_verifier`) when a reserve action flushes to HA.
        # `_result` writes ONLY to `_last_reserve_level_desired`. Without
        # this split the two writers ping-ponged 20↔60 each tick under a
        # standing hold with deadband suppressing dispatch → the
        # write-verify supersession belt fired every tick and the sweep
        # never verified reserve for the hold's duration.
        # Unit: % SOC (0-100), semantic: floor (minimum).
        self._last_reserve_level_desired: int | None = None
        # EC storm/blind Stage A D-A2: the current tick's registered reserve
        # floor (`decision.reserve_floor` while holding, else None). ENTRY-
        # RESET at the top of `determine_mode`; folded by `_reserve_action`
        # (the sole stamper of `_last_reserve_level_desired`).
        self._tick_reserve_floor: int | None = None
        # EC reserve oracle phase 2 (4.5) — RAM-only dispatch stamps, written
        # ONLY by `EnergyCoordinator._record_reserve_dispatch` (the single
        # choke point of all four reserve dispatch points). Attempt = every
        # dispatch (any status; rule G). Landed = APPLIED only, i.e. the
        # service call did not raise (rule L, D2 trigger b, D1.4). Restart =
        # None: rule G ungated once, rule L silent until the first landed
        # dispatch (C13, known limit).
        self._reserve_last_attempt_value: int | None = None
        self._reserve_last_attempt_at: Any = None
        self._reserve_last_ok_value: int | None = None
        self._reserve_last_ok_at: Any = None
        # Round 3: the (strategy, effective) desires in force when the
        # ledger anchor `_last_reserve_level_at` was last set.
        self._ledger_anchor_desires: tuple | None = None
        # Fix-up D-MED-2: the last attempt raised (FAILED / timer DEFERRED).
        self._reserve_last_attempt_failed: bool = False
        # Fix-up D-MED-1: decision time of the last emitted nudge (a raise
        # nudges at most once per RESERVE_RESEND_MIN_GAP_S).
        self._reserve_last_nudge_at: Any = None
        self._reserve_last_nudge_pair: Any = None
        # D1.3 — which reference the last sighted `_reserve_action` used
        # (exposed as `reserve_reference_source`).
        self._reserve_reference_source: str | None = None
        # D-A3 blind-episode flags (RAM-only; reset on every sighted tick).
        self._blind_raised: bool = False
        self._blind_pre_raise: int | None = None
        self._blind_operator_override: bool = False
        # EC storm Stage B D-B3: RAM hold memory keyed on alert message ID
        # (`inclement.update_alert_memory`); lost on restart (§12 limit 15).
        self._inclement_alert_memory: dict[str, dict[str, Any]] = {}
        # D-B3 feed health of the last decision (attr `inclement_alerts_stale`).
        self._inclement_alerts_stale: bool = False
        self._nws_ts_unresolved_warned: bool = False
        # D-B2/D-B3 ledger rows (`inclement_code_drift`,
        # `inclement_memory_cleared`) queued by the decision, drained by
        # `EnergyCoordinator._inclement_rows_tick` after determine_mode.
        self._inclement_pending_rows: list[tuple[str, str, dict[str, Any]]] = []
        self._inclement_drift_seen: set[tuple[str, str | None, str]] = set()
        # D-B6 pre-charge latch: prepare alert ID -> "engaged" | "reached"
        # (RAM; advanced in fusion every tick, "engaged" set only by the
        # pre-onset emission). Not persisted (one extra on->off per restart).
        self._preonset_precharge_latch: dict[str, str] = {}
        # Stage E E2.2: frozen pre-onset buy schedule per prepare alert ID ->
        # (S: UTC slot starts, T: event time, target). RAM; purged with the
        # latch, deleted on eligibility loss and every observation-mode tick.
        self._preonset_buy_schedule: dict[str, tuple] = {}
        # Stage C D-C2 forecast-confirmation latch: alert ID -> its end.
        # Confirmed stays confirmed to the alert's end (no buy/hold flap).
        self._forecast_confirm_latch: dict[str, datetime] = {}
        # Last tick's classification + forecast evaluation (attrs only).
        self._last_inclement_classification: Any = None
        # Stage E E1.7 `inclement_selection` attr (display only).
        self._last_inclement_selection_attr: dict[str, Any] | None = None
        self._last_forecast_eval: dict[str, Any] | None = None
        # Per-tick grid-buy stamp (ENTRY-RESET in determine_mode): set only
        # by an inclement CFG-on emission; read by EnergyCoordinator's
        # grid-buy NM hook after determine_mode returns.
        self._tick_grid_buy: dict[str, Any] | None = None
        # Forecast-confirmed alert IDs of the last inclement evaluation (the
        # set fusion gated on); the grid-buy stamp names a record from it.
        self._last_forecast_confirmed: frozenset[str] = frozenset()
        self._tick_preonset_engaged_id: str | None = None
        # D-B7 Storm Guard state (display attr; set by EnergyCoordinator).
        self._storm_guard_state: str | None = None
        # v5.17.2 — sibling DESIRED fields for the other two surfaces so
        # the write-verify reversion sweep can retire a stale record when
        # the strategy no longer wants the old commanded value (i.e. the
        # oracle has converged on the current intent, but the deadband
        # suppresses a fresh dispatch → no supersession → stale record
        # re-alarms forever). Written by `_result()` alongside
        # `_last_reserve_level_desired`; read by
        # `WriteVerifier._sweep_surface`.
        self._last_charge_from_grid_desired: bool | None = None
        self._last_storage_mode_desired: str | None = None
        # v5.17.5 D3 — shared monotonic timestamp; written by _result()
        # whenever the desired-* fields are stamped. None post-boot until
        # first _result run; WriteVerifier treats None as "desire not yet
        # sighted → stand down".
        self._desired_stamped_at: Any = None
        # v5.15.x — commanded-value ledgers + SOC-fallback state for
        # write-verification (see PLANNING_envoy_write_verification_and_redundancy.md).
        self._last_reserve_level_at: Any = None
        self._last_charge_from_grid_command: bool | None = None
        self._last_charge_from_grid_command_at: Any = None
        self._last_storage_mode_command: str | None = None
        self._last_storage_mode_command_at: Any = None
        self._soc_lkg: float | None = None
        self._soc_lkg_at: Any = None
        self._last_soc_divergence_at: Any = None
        self._soc_source_last: str = "envoy"
        # EC-DEGRADED-DATA-POLICY-1 Phase 1.
        # `_tick_soc_source` — the resolver tier captured ONCE per
        # `determine_mode` call, right after its SOC read. Every in-tick
        # consumer (D3 withhold in `_result`, D4 page, D5 attrs, the D2a
        # coordinator capture) reads THIS, never `_soc_source_last`, which
        # any later `battery_soc` read (HVAC, DP, `_result`'s own `soc` key)
        # can re-stamp mid-tick (Bug Class #57 torn read). None until the
        # first `determine_mode`.
        self._tick_soc_source: str | None = None
        # D3 — per-tick flag; entry-reset at the top of determine_mode.
        self._grid_charge_withheld_untrusted: bool = False
        # B2 (resilience A2): the D3 withhold's CFG turn_off RAISED this
        # tick (set by the coordinator's write tap; entry-reset per tick).
        self._grid_charge_withhold_dispatch_failed: bool = False
        # D1 — stream tier trust state machine (persisted, event-saved).
        # EC-SOURCE-FAILOVER D2: starts `unproven` (earned, never assumed).
        # States: unproven -> trusted (N agreements vs fresh native);
        # trusted/unproven -> quarantined (divergence); quarantined ->
        # unproven (2 agreements, counter reset); trusted -> unproven (lapse).
        self._soc_stream_trust: str = "unproven"
        self._soc_stream_trust_since: Any = None
        self._stream_div_count: int = 0
        self._stream_agree_count: int = 0
        self._stream_last_compared_at: Any = None
        self._stream_last_delta: float | None = None
        self._d1_stream_div_nm_date: str | None = None
        # D2 lapse anchor: last agreeing compared sample (not persisted —
        # restore always yields `unproven`).
        self._stream_last_agree_at: Any = None
        # D2 diagnostics: when the stream last entered `unproven`, and the
        # seconds it has stayed `unproven` while native was fresh.
        self._stream_unproven_since: Any = None
        self._stream_unproven_native_fresh_s: float = 0.0
        self._stream_unproven_acc_at: Any = None
        # D3 reconnect settle (not persisted).
        self._stream_settle_until: Any = None
        self._stream_settle_anchor: Any = None
        self._stream_settle_first: Any = None
        self._stream_same_as_native_warned: bool = False
        self._stream_seen_unavailable: bool = False
        self._stream_last_read_at: Any = None
        self._stream_prev_value: float | None = None
        # D3 slew reference: last value served by the NATIVE tier (written
        # on the native path even with no stream configured; internal only).
        self._soc_native_last_value: float | None = None
        self._soc_native_last_at: Any = None
        # D4 — untrusted-before-boundary page. Wall-clock dwell anchor +
        # per-boundary latches (persisted under `ec_untrusted_page_latch`).
        self._untrusted_since: Any = None
        self._untrusted_page_boundary_iso: str | None = None
        # R2-8 — CFG "unknown forced ON" page latch (same blob).
        self._cfg_unknown_page_boundary_iso: str | None = None
        # LKG wave 1 D2 — solar production upper-envelope LKG. Stamped by
        # `solar_production_w` on every healthy live read; consumed by
        # `solar_production_w_envelope()`. Mirrors the SOC LKG shape.
        self._solar_prod_lkg_w: float | None = None
        self._solar_prod_lkg_at: Any = None
        self._solar_prod_source_last: str = "envoy"
        # Fix-up A-LOW-1: explicit init so the one-shot INFO log latch is
        # not resurrected by RestoreEntity / repeat construction paths.
        self._solar_nameplate_fallback_logged: bool = False
        # v5.20.0 D2 — read-side telemetry divergence + tier-disagreement +
        # cloud settings-lag. State machine variables: dwell start-times
        # (None = idle), active-alert booleans, last observed values, and
        # per-day NM latch dates (mirrors WriteVerifier._nm_trip_date_by_surface
        # per-day-per-key pattern). D2 does NOT alter any control decision;
        # it OBSERVES the SOC read side and cloud settings freshness.
        # Fix-up D-HIGH-1: SEPARATE above/below dwell timers per detector.
        # The initial build shared one `first_at` across the fire and
        # clear branches — during normal SOC convergence (envoy briefly
        # dips below cloud, then back above threshold), the shared timer
        # would carry over from the below branch and instant-fire on the
        # next above tick (and symmetrically instant-clear from a
        # transient above during an outage recovery). Splitting the
        # timers isolates each regime.
        self._d2_soc_div_above_first_at: Any = None
        self._d2_soc_div_below_first_at: Any = None
        self._d2_soc_div_active: bool = False
        self._d2_soc_div_last_delta: float | None = None
        self._d2_soc_div_nm_date: str | None = None
        self._d2_cloud_lag_above_first_at: Any = None
        self._d2_cloud_lag_below_first_at: Any = None
        self._d2_cloud_lag_active: bool = False
        self._d2_cloud_lag_last_age_s: float | None = None
        self._d2_cloud_lag_nm_date: str | None = None
        # Tier-disagreement observability — last-tick snapshot for the
        # `soc_resolution` attribute. Populated by `_evaluate_soc_resolution`.
        self._d2_resolver_tier: str | None = None
        self._d2_tier_disagreement_pp: float | None = None
        self._d2_cloud_soc_age_s: float | None = None
        self._d2_primary_soc: float | None = None
        self._d2_cloud_soc: float | None = None
        self._d2_lkg_soc: float | None = None
        self._d2_lkg_age_s: float | None = None
        # H1 (2026-07-13): default ALL THREE battery control surfaces to
        # cloud-first writes. Keys mirror the _get_entity(role="write")
        # lookup keys used by `_result`, the EVSE-hold overlay, and the
        # LKG blip-latch (W-5 coherence: writes AND command-state reads
        # both consume the cloud leg). Local entities remain configured
        # for the secondary-witness path in the reversion sweep.
        from .energy_const import ENERGY_CLOUD_FIRST_WRITES
        _cloud_first = bool(ENERGY_CLOUD_FIRST_WRITES)
        self._write_failover_by_surface: dict[str, bool] = {
            "charge_from_grid": _cloud_first,
            "reserve_soc_number": _cloud_first,
            "storage_mode": _cloud_first,
        }
        self._write_verifier: Any = None
        self._solar_classification_mode = solar_classification_mode
        self._custom_solar_thresholds = custom_solar_thresholds

        # Phase A: Off-peak drain targets by tomorrow's solar class
        dt = offpeak_drain_targets or {}
        self._drain_targets: dict[str, int] = {
            "excellent": dt.get("excellent", DEFAULT_OFFPEAK_DRAIN_EXCELLENT),
            "good": dt.get("good", DEFAULT_OFFPEAK_DRAIN_GOOD),
            "moderate": dt.get("moderate", DEFAULT_OFFPEAK_DRAIN_MODERATE),
            "poor": dt.get("poor", DEFAULT_OFFPEAK_DRAIN_POOR),
            # OFFPEAK-DRAIN-VERYPOOR-SLIDER-1: dedicated default (mirrors
            # poor at 30 by default; operator-tunable via Number entity).
            # Legacy fallback to `poor` retained for pre-slider entries.
            "very_poor": dt.get("very_poor", dt.get("poor", DEFAULT_OFFPEAK_DRAIN_VERY_POOR)),
            "unknown": dt.get("unknown", DEFAULT_OFFPEAK_DRAIN_UNKNOWN),
        }

        # Phase B (v4.3.4 → v4.5.0): the SOC trigger gate is GONE. v4.5.0's
        # arbitrage gate is forecast-class only. The previous _arbitrage_trigger
        # field is removed per the D2 acceptance criteria.
        self._arbitrage_enabled = arbitrage_enabled
        # Canonical name post-v4.5.0 D2.
        self._peak_buffer_target = (
            peak_buffer_target if peak_buffer_target is not None
            else arbitrage_soc_target
        )
        self._arbitrage_active = False

        # EC energy strategy revision build 1 (PLANNING_ec_energy_strategy_
        # revision.md REV 3 / REV 2 F2, F5, F6, F8).
        # `_peak_buffer_target` above is the operator CAP (setter + validators
        # + logging only). Every decision read goes through
        # `effective_peak_buffer_target(now, tou_period)` (R2 need-sized fill);
        # an AST lint pins the raw-read allowlist.
        self._buffer_need_enabled: bool = DEFAULT_ENERGY_BUFFER_NEED_ENABLED
        self._buffer_need_margin: float = float(DEFAULT_ENERGY_BUFFER_NEED_MARGIN)
        # Window net-load forecast pushed by EnergyCoordinator's forecast
        # background task (`set_window_net_load_forecast`): dict with
        # key (season, start_hour, end_hour), kwh, days, computed_at; None
        # until the first push (boot) → effective target = cap.
        self._window_net_forecast: dict[str, Any] | None = None
        # Diagnostics of the LAST effective-target evaluation made on the
        # decision path (stamped in determine_mode; display reads these).
        self._tick_effective_buffer_target: int | None = None
        self._buffer_need_source: str = "cap"
        self._buffer_need_value: int | None = None
        # R1 (no off-peak drain of energy a scheduled grid refill will
        # replace). Per-night latch keyed on the target boundary:
        # {"boundary": datetime, "floor": int | None}. Decided at the first
        # off-peak decision tick that sees a new boundary; re-decided only
        # on a boundary change, a chunk reset (TOU into off_peak) or when
        # attain actually starts. `_tick_r1_floor` is the per-tick value the
        # WAIT floor and the drain fallback read (entry-reset each tick).
        self._prepeak_preserve_enabled: bool = DEFAULT_ENERGY_PREPEAK_PRESERVE_ENABLED
        self._r1_latch: dict[str, Any] | None = None
        self._tick_r1_floor: int | None = None
        # D-LOW-4 dead-band: (window boundary, held need) for the current
        # target window.
        self._buffer_need_held: tuple[Any, int] | None = None
        # R2 fire check / zero-fire trip-wire (`_tally_buffer_need_night`):
        # the open night's tally, the last closed night's summary (status
        # attrs) and the queue EnergyCoordinator drains into NM.
        self._r2_night: dict[str, Any] | None = None
        self._r2_last_night: dict[str, Any] | None = None
        self._r2_tripwire_pending: list[dict[str, Any]] = []
        # Build 2 (operator 2026-12-02) R2 shortfall trip-wire: the open
        # watch for the last R2-sized window, the last closed shortfall
        # (status attr) and the NM queue EnergyCoordinator drains.
        self._r2_shortfall_watch: dict[str, Any] | None = None
        self._r2_last_shortfall: dict[str, Any] | None = None
        self._r2_shortfall_pending: list[dict[str, Any]] = []

        # EC strategy revision build 2: battery round-trip efficiency, read
        # ONLY through `round_trip_efficiency` (AST lint
        # test_ec_strategy_revision_b2.py::test_rte_read_only_via_accessor).
        # Rung 3 Number "Battery Round-Trip Efficiency"; ARBITRAGE_RTE is
        # the fallback default.
        self._rte: float = float(ARBITRAGE_RTE)
        # Monthly measure-and-warn result (energy_rte_measure.RteMeasurer).
        self._rte_measured: dict[str, Any] = {
            "battery_rte_measured": None,
            "battery_rte_measured_at": None,
            "battery_rte_measured_days": None,
        }
        # EC strategy revision build 2 — R3b summer peak export (DTG). The
        # enable is the rung-3 switch; the rest are rung-1 constants
        # (operator parsimony ruling 2026-12-02), held as attributes so a
        # test or a future promotion reads one place.
        from .energy_const import (
            DEFAULT_ENERGY_PEAK_EXPORT_ENABLED as _D_PXE,
            PEAK_EXPORT_FLOOR_PCT as _PXF,
            PEAK_EXPORT_NEED_MARGIN as _EXM,
            SUMMER_EXPORT_FILL_TARGET_PCT as _SBT,
            PEAK_EXPORT_WEAR_COST_CENTS as _WEAR,
        )
        self._peak_export_enabled: bool = bool(_D_PXE)
        self._peak_export_floor: int = int(_PXF)
        self._export_need_margin: float = float(_EXM)
        self._summer_buffer_target: int = int(_SBT)
        self._wear_cost_cents: float = float(_WEAR)
        # Pushed by EnergyCoordinator from the DTG reconciler: entities
        # configured, and the write leg healthy (last reconcile confirmed).
        self._dtg_configured: bool = False
        self._dtg_leg_healthy: bool = False
        # Summer peak hourly net-load forecast (EC forecast task):
        # {"date": date, "hourly": {hour: kWh}, "days": int, "computed_at"}.
        self._peak_export_forecast: dict[str, Any] | None = None
        # Per-tick captures (ENTRY-RESET at the top of determine_mode; set
        # only on the sighted path). `_tick_export_planned` is THE one
        # export_planned_today predicate (fill seam + DTG reconciler);
        # `_tick_dtg_desired` = (desired_on, stop_level, reason).
        self._tick_export_planned: bool = False
        self._tick_export_grid_cap: int | None = None
        self._tick_export_reason: str = "no_decision"
        self._tick_dtg_desired: tuple[bool, int | None, str] = (
            False, None, "no_decision",
        )
        # REV 5: the day's held stop (date, stop) and the day the stop was
        # reached (no re-arm). RAM only by design.
        self._export_stop_held: tuple[Any, int] | None = None
        self._export_stop_reached_day: Any = None

        # dp-drain-target-value-stamp — cross-tick VALUE STAMP consumed by
        # EnergyCoordinator DP tick. Stamped only inside determine_mode's
        # off_peak drain-fallback branch (post partial_hold clamp). Reset
        # to None as the FIRST executable statement of determine_mode so
        # any tick that does NOT reach the drain-fallback returns leaves
        # a None value — DP consumers then decline / release rather than
        # re-using a prior tick's value (D2-HIGH-1 inter-tick refill guard).
        self._offpeak_drain_branch_target: int | None = None

        # v4.5.0 D1: phased state machine. WAIT/CHARGE/HOLD apply within
        # the off-peak chunk leading into the next high-rate transition.
        # DISCHARGE is the existing peak/mid_peak path. Phase resets to
        # "n/a" outside off-peak or when arbitrage gate doesn't fire.
        self._arbitrage_phase: str = ARBITRAGE_PHASE_NA
        self._arbitrage_chunk_completed: bool = False
        # One-shot flag — TRUE after first CHARGE-window forecast re-check
        # in this off-peak chunk (don't re-check repeatedly per plan).
        self._chunk_recheck_done: bool = False
        self._arbitrage_charge_lead_time_min: int = self._clamp_lead_time(
            arbitrage_charge_lead_time_min
        )
        # v4.5.0.2: defensive grid-import guard threshold (kW). When
        # actual grid import exceeds this during a CHARGE tick, the
        # chunk is aborted (chunk_completed=True, return WAIT) to
        # protect against undersized breakers. One-shot per chunk.
        #
        # v5.5.x cycle (expose+default-off): when the new enable toggle
        # is False (the default), collapse the effective threshold to
        # `float('inf')`. Every downstream consumer is a `snap[0] > self.
        # _arbitrage_grid_import_guard_kw` comparison (helper
        # `_grid_import_guard_triggered()` + 3 inline sites + the
        # 2-trip chunk-lock), all of which naturally no-op when the
        # threshold is inf. This is a SINGLE load-bearing assignment
        # at the chokepoint — by design, no per-site edits are needed
        # (avoids Bug Class #53 "computed-but-not-consumed / one missed
        # site"). The raw configured kW and the enabled bool are
        # preserved separately for sensor-attr honesty (see
        # `get_status()` below).
        # v5.5.x cycle (c): NO silent finite default. If the operator
        # never supplied a kw (None), the configured surface reports None
        # AND the effective threshold collapses to inf — i.e. enabled=True
        # but kw=None is treated as DISABLED (belt-and-suspenders against
        # hand-edited configs that bypass config-flow validation).
        self._arbitrage_grid_import_guard_enabled: bool = bool(
            arbitrage_grid_import_guard_enabled
        )
        # v5.5.x fix-up (FIX 2): a hand-edited config that sets
        # `kw=0`, `kw<0`, NaN, or inf with `enabled=True` MUST NOT be
        # accepted as a finite 0 / negative threshold (which would trip
        # the guard on every tick and brick arbitrage grid-charge).
        # Treat any non-finite or ≤0 value as if it were None — the
        # configured surface reports None AND the effective threshold
        # collapses to inf. This matches the documented "enabled but no
        # valid threshold → treated as DISABLED" runtime defence.
        import math as _math
        if arbitrage_grid_import_guard_kw is None:
            self._arbitrage_grid_import_guard_kw_configured: float | None = None
        else:
            try:
                _coerced = float(arbitrage_grid_import_guard_kw)
            except (TypeError, ValueError):
                _coerced = None
            if (
                _coerced is None
                or not _math.isfinite(_coerced)
                or _coerced <= 0
            ):
                self._arbitrage_grid_import_guard_kw_configured = None
            else:
                self._arbitrage_grid_import_guard_kw_configured = _coerced
        if (
            self._arbitrage_grid_import_guard_enabled
            and self._arbitrage_grid_import_guard_kw_configured is not None
        ):
            self._arbitrage_grid_import_guard_kw: float = (
                self._arbitrage_grid_import_guard_kw_configured
            )
        else:
            self._arbitrage_grid_import_guard_kw = float("inf")
        # FIX 3 (observability): when the operator requested the guard
        # ON but supplied no valid threshold (None / coercion failure /
        # ≤0 / non-finite), the runtime defence silently disables it.
        # Emit ONE warning at construction so this state is observable
        # (don't spam per-tick).
        if (
            self._arbitrage_grid_import_guard_enabled
            and self._arbitrage_grid_import_guard_kw_configured is None
        ):
            _LOGGER.warning(
                "Arbitrage grid-import guard requested ON but no valid "
                "threshold supplied (raw=%r) — guard is being treated "
                "as DISABLED (effective threshold inf). Set a positive "
                "finite kW (e.g. amps × 240 × 0.8 ÷ 1000) to enforce it.",
                arbitrage_grid_import_guard_kw,
            )
        # Diagnostic surface — populated when the guard fires, so the
        # sensor and tests can assert on the abort cause.
        self._arbitrage_guard_aborted_at: str | None = None
        self._arbitrage_guard_aborted_kw: float | None = None
        # Consecutive guard-trip counter — only lock the chunk after the
        # cap is exceeded on N consecutive CHARGE ticks, so a single
        # battery-CT-lag tick at charge entry can't kill the whole chunk.
        self._arbitrage_guard_consecutive_trips: int = 0

        # v4.5.0 D8 hookup. May be None when constructed from a test
        # harness or before the EnergyCoordinator finishes wiring.
        self._tou = tou_engine

        # Cycle EC/HC reboot pickup — D1 attainability rate observation.
        # Trailing window of (timestamp, soc) samples used to compute the
        # observed net charge rate (%/hour). Capped at ATTAIN_RATE_WINDOW_TICKS
        # + 1 (need K samples to compute K deltas). Empty on cold boot →
        # predicate defers one cycle so we don't trigger on a synthetic rate.
        self._attain_soc_history: list[tuple[datetime, float]] = []

        # Fix-up pass 3 (Pass-2 reviewers P2A-CRIT-1 / P2B-CRIT-1 /
        # C2-CRIT-1): tri-state attain phase. {"inactive", "charging",
        # "holding"}. "holding" is a PERSISTENT state (re-emitted every
        # tick) — not a one-shot — so the buffer is held at peak_buffer_
        # target through boundary handoff. The OLD one-tick HOLD emission
        # let the drain-target fallback release the buffer pre-boundary
        # (A-CRIT-1 defect 3 / P2A-CRIT-1 / C2-CRIT-1 / P2B-CRIT-1).
        # Reboot recovery is now derived from observable hardware state
        # (see _adopt_attain_state_from_hardware) — RAM-only latch
        # behavior caused B-HIGH-3 / P2A-CRIT-2 / P2B-CRIT-2 / C2-CRIT-2.
        self._attain_state: str = "inactive"
        # Observability (operator-requested pre-deploy): last computed entry
        # projection internals, surfaced via get_status() so "why did/didn't
        # attain fire" is answerable from the dashboard. Since R7.1 the
        # hold-current site refreshes these every tick while latched (NOT
        # entry-frozen), mirroring the decision's own projection.
        self._attain_projected_soc: float | None = None
        self._attain_solar_term_pct: float | None = None
        # R7.1 (I-NE3 mirrors-decision): horizon minutes used for the
        # projection the decision CONSUMED, mirrored from the same
        # `ProjectionResult.horizon_min` field. Published alongside
        # `_attain_projected_soc` so the reason string + sensor attr
        # cannot drift from the value the decision actually acted on.
        self._attain_projection_horizon_min: float | None = None
        # First-decision-tick reboot adoption guard — clears once we have
        # run reboot recovery exactly once.
        self._attain_reboot_recovered: bool = False
        # M5: one-shot operator/Enphase-drift log gate — fire INFO once
        # per chunk when cfg is observed OFF while we are charging.
        self._attain_drift_logged: bool = False
        # Tick counter for M5: only enforce the cfg-OFF drift policy
        # after our own command has had a chance to land (cfg actuation
        # has measured ~35-min cloud lag). Counts charging ticks; reset
        # on any non-charging transition.
        self._attain_charging_ticks: int = 0
        # P3-HIGH-3 (pass-4): drift detection requires a real ON→OFF
        # TRANSITION. "Never became ON yet" is actuation lag (the measured
        # ~35-min Enphase cloud envelope), not operator/Enphase drift, so
        # the chunk must NOT self-abort while we are still waiting for the
        # commanded ON to land. We flip this latch only once we OBSERVE
        # cfg=True while charging; subsequently a cfg=False reading is a
        # genuine drift event. Reset on any non-charging transition.
        self._attain_cfg_observed_on: bool = False

        # arbitrage_solar_attainability_ladder D1: rung classifier state.
        #   _arbitrage_intent — emitted by _classify_attain_rung each tick.
        #     None    → no pause requested (rung-0; gate stays closed by
        #               forecast OR by rung-0 attainability).
        #     "redirect" → rung-1: EVs paused to redirect their solar to
        #               battery, no grid charge commanded.
        #     "breaker"  → rung-2: gate opens; grid charge commanded;
        #               EVs MUST be paused for compound-load protection.
        #     Read by EnergyCoordinator (energy.py) to thread into
        #     EVChargerController.determine_arbitrage_actions(pause_reason=).
        self._arbitrage_intent: str | None = None
        # Rung-0 / rung-1 latches with 3%/3% hysteresis. Cold boot: both
        # False (conservative; rung-2 fall-through fires only if forecast
        # gate was open AND classifier reached the rung-2 branch).
        self._arb_rung0_latch: bool = False
        self._arb_rung1_latch: bool = False
        # EV-ARBITRAGE-RUNG1-WAIT-OSCILLATION-1 D2: tick `now` at which the
        # rung-1 latch was taken (sole writer = the rung-1 entry). Read only
        # under latch=True to hold the latch until the rate window is all
        # post-pause. Not restored across restart (latch is not either).
        self._arb_rung1_latched_at: datetime | None = None
        # D3: EV kW not covered by grid import (the rung-1 entry credit),
        # stamped only on ticks that evaluated rung-1 entry; per-tick reset
        # in determine_mode. Display only.
        self._arb_last_redirectable_kw: float | None = None
        # Diagnostic snapshot of last classification — surfaces "why did/
        # didn't the gate open" symmetrically with the v5.3.8 attain
        # projection internals at __init__ above.
        self._arb_last_rung: str | None = None
        self._arb_last_projection_rung0: float | None = None
        self._arb_last_projection_rung1: float | None = None
        # Bug Class #55 observability (v5.17.2): last gate outcome stamp so
        # get_status() can answer "why did/didn't the gate open" without
        # re-running the classifier. Values:
        #   "disabled"        — arbitrage_enabled False
        #   "closed_forecast" — forecast gate not open (target_day OK)
        #   "closed_rung_0"   — forecast open but rung-0 (solar attain)
        #   "closed_rung_1"   — forecast open but rung-1 (EV redirect)
        #   "open"            — forecast open AND rung-2 (proceed)
        # Side-effect-free beyond assignment — display-layer only.
        self._arb_last_gate_outcome: str | None = None

        # Inclement-weather reserve cycle: per-tick cached fused decision.
        # Re-derived once per determine_mode tick (keyed by the tick's `now`);
        # attribute reads consult the cache rather than re-evaluating.
        self._last_inclement_decision: Any = None
        self._last_inclement_decision_at: datetime | None = None
        self._last_inclement_gated_out: tuple[str, ...] = ()
        # Last (tier, hold_depth) emitted via SIGNAL_INCLEMENT_STATE_CHANGED —
        # used to fire the signal only on transitions.
        self._last_inclement_signal_state: tuple[str, str] | None = None

        # v4.5.0 D3: multi-day Solcast lookback toggle + entity ID.
        # (Property `_attain_active` defined later as a tri-state
        # compatibility alias — tests / external readers that set
        # `_attain_active = True` historically map to `charging`.)
        # Used by classify_solar_day_n + arbitrage gate broadening.
        self._multi_day_horizon_enabled: bool = multi_day_horizon_enabled
        self._solcast_day_3_entity: str | None = solcast_day_3_entity

    @staticmethod
    def _clamp_lead_time(value: int) -> int:
        """Clamp arbitrage_charge_lead_time_min to [MIN_…, MAX_…].

        v4.5.0 D2 enforces the same range at the entity layer
        (NumberMode.BOX with native_min/max), but coordinator-level
        callers (programmatic, tests) must also be safe — so we clamp
        here too. Caller should log a warning when clamping fires; this
        method is silent because it's called from __init__ where logging
        is OK to skip.
        """
        try:
            v = int(value)
        except (TypeError, ValueError):
            return DEFAULT_ARBITRAGE_CHARGE_LEAD_TIME_MIN
        return max(
            MIN_ARBITRAGE_CHARGE_LEAD_TIME_MIN,
            min(MAX_ARBITRAGE_CHARGE_LEAD_TIME_MIN, v),
        )

    def _get_entity(
        self,
        key: str,
        default: str | None = None,
        *,
        role: str = "read",
    ) -> str | None:
        """Get entity ID from config or default.

        v4.3.1: default is now optional (None).
        v5.15.x D3.1 (dormant): ``role`` kwarg is scaffolding for future
        cloud write-failover. Backwards compatible — ``role="read"``
        (default) preserves all existing behavior. When ``role="write"``
        AND the per-surface failover flag is True, the cloud oracle
        entity is returned. Ships DORMANT.
        """
        if role == "write" and self._write_failover_by_surface.get(key):
            cloud = self._cloud_write_target(key)
            if cloud is not None:
                return cloud
        return self._entities.get(key, default)

    def _cloud_write_target(self, key: str) -> str | None:
        """Coherent cloud write target for a failover surface (W-5).

        H1 (2026-07-13): return None when the cloud oracle key is not
        EXPLICITLY configured in ``_entities``. Live-deployment defaults
        come from ``_build_entity_map`` which populates the cloud keys
        with the DEFAULT_CLOUD_* constants at config-entry setup so
        cloud-first is effective without operator config; tests that
        stub only the local entity see None → fall back to local.

        Fix-up A-HIGH-2 (2026-07-13): treat explicit-empty (``""``) as
        falsy — same effect as None. Previously `_get_entity` would
        return "" as the write target ("" is not None), causing dispatch
        with no entity_id + per-cycle exceptions. Now a blanked cloud
        oracle field COHERENTLY DEMOTES the surface's write routing
        back to the local leg (both writes and command-state reads on
        that surface). One-time INFO log documents the demotion so
        operators see it in the log; the config_flow data_description
        also says blanking reverts routing to local.
        """
        map_ = {
            "charge_from_grid": "cloud_charge_from_grid_oracle",
            "reserve_soc_number": "cloud_reserve_oracle",
            "storage_mode": "cloud_storage_mode_oracle",
        }
        cloud_key = map_.get(key)
        if cloud_key is None:
            return None
        cloud = self._entities.get(cloud_key)
        if not cloud:  # None or "" (explicit disable)
            # One-time INFO documenting the coherent demotion.
            if not hasattr(self, "_cloud_demote_logged"):
                self._cloud_demote_logged: set[str] = set()
            if key not in self._cloud_demote_logged:
                _LOGGER.info(
                    "Battery write routing: cloud oracle for %s is unset — "
                    "coherently demoting BOTH writes and command-state "
                    "reads on this surface to the local leg",
                    key,
                )
                self._cloud_demote_logged.add(key)
            return None
        return cloud

    def _get_state_float(self, entity_id: str | None) -> float | None:
        """Get numeric state from an entity. None entity_id → None."""
        if entity_id is None:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        try:
            return float(state.state)
        except (ValueError, TypeError):
            return None

    def _get_state_str(self, entity_id: str | None) -> str | None:
        """Get string state from an entity. None entity_id → None."""
        if entity_id is None:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        return state.state

    def _get_state_bool(self, entity_id: str | None) -> bool | None:
        """Get boolean state from a switch entity. None entity_id → None."""
        if entity_id is None:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        return state.state == "on"

    @property
    def battery_soc(self) -> float | None:
        """Current battery state of charge (%).

        v5.15.x D2 — three-tier resolver: primary Envoy → LKG (<5min) →
        cloud fallback. None only when all three are unavailable.
        """
        from homeassistant.util import dt as dt_util
        from .energy_const import (
            DEFAULT_CLOUD_BATTERY_SOC_FALLBACK_ENTITY,
            DEFAULT_SOC_LKG_MAX_AGE_S,
            DEFAULT_SOC_CLOUD_FALLBACK_MAX_AGE_S,
            DEFAULT_BATTERY_SOC_PRIMARY_MAX_AGE_S,
        )
        # ENVOY-PRODUCTION-STALE-1 D2-A: fresh-read the PRIMARY SOC. A
        # frozen Envoy SOC (stamp older than
        # DEFAULT_BATTERY_SOC_PRIMARY_MAX_AGE_S) returns None → LKG (up
        # to DEFAULT_SOC_LKG_MAX_AGE_S) → cloud fallback. Bug Class #63
        # discriminator: the sequential stale-trust horizon is visible
        # via `_soc_source_last` transitions, NOT value.
        primary = self._read_fresh_float(
            self._get_entity("battery_soc"),
            DEFAULT_BATTERY_SOC_PRIMARY_MAX_AGE_S,
            stamp="last_reported",
        )
        if primary is not None:
            self._soc_lkg = primary
            self._soc_lkg_at = dt_util.utcnow()
            # EC-SOURCE-FAILOVER D3: slew reference = last NATIVE value
            # (never the LKG, which served stream reads re-anchor).
            self._soc_native_last_value = primary
            self._soc_native_last_at = self._soc_lkg_at
            self._soc_source_last = "envoy"
            try:
                self._check_soc_source_divergence(primary)
            except Exception:
                _LOGGER.debug("divergence check raised (swallowed)", exc_info=True)
            return primary
        # EC-DEGRADED-DATA-POLICY-1 D1 — local stream tier (kill-switched,
        # fail-closed: any failed guard returns None and the resolver
        # falls through to LKG → cloud exactly as before). A trusted
        # stream read re-anchors the LKG so `soc_envelope()` stays tight.
        stream = self._read_stream_soc(check_trust=True)
        if stream is not None:
            self._soc_lkg = stream
            self._soc_lkg_at = dt_util.utcnow()
            self._soc_source_last = "stream"
            return stream
        if self._soc_lkg is not None and self._soc_lkg_at is not None:
            age = (dt_util.utcnow() - self._soc_lkg_at).total_seconds()
            if age <= DEFAULT_SOC_LKG_MAX_AGE_S:
                self._soc_source_last = "lkg"
                return self._soc_lkg
        fb_eid = self._get_entity(
            "battery_soc_cloud", DEFAULT_CLOUD_BATTERY_SOC_FALLBACK_ENTITY,
        )
        fallback = self._get_state_float(fb_eid)
        if fallback is not None:
            # Fix-up A-HIGH-3 — unit-guard the fallback AT CONSUMPTION.
            # The divergence check already refuses to alert on non-'%'
            # units, but the resolver used to return the raw value which
            # could inject a fractional or W-scale reading straight into
            # strategy math. Fail-safe: on non-'%' unit or clearly
            # out-of-range value, return None (gates hold, same as a
            # dead primary today). Log once per transition into this
            # state to avoid spam.
            fb_unit = None
            try:
                st = self.hass.states.get(fb_eid) if fb_eid else None
                if st is not None:
                    fb_unit = st.attributes.get("unit_of_measurement")
            except Exception:  # noqa: BLE001
                fb_unit = None
            if fb_unit is not None and str(fb_unit).strip() not in ("", "%"):
                if self._soc_source_last != "fallback_unit_reject":
                    _LOGGER.warning(
                        "SOC cloud fallback %s has non-%% unit=%r — "
                        "refusing to use (fail-safe: soc=None). Fix the "
                        "wiring before treating this as available.",
                        fb_eid, fb_unit,
                    )
                self._soc_source_last = "fallback_unit_reject"
                return None
            if not (0.0 <= fallback <= 100.0):
                if self._soc_source_last != "fallback_range_reject":
                    _LOGGER.warning(
                        "SOC cloud fallback %s value %.3f outside 0-100 — "
                        "refusing to use (fail-safe: soc=None).",
                        fb_eid, fallback,
                    )
                self._soc_source_last = "fallback_range_reject"
                return None
            # v5.17.5 A1 — wall-clock staleness gate. `_get_state_float`
            # only rejects unknown/unavailable; a stale-but-numeric cloud
            # SOC (Enphase cloud stopped updating hours ago, entity state
            # frozen at last observed value) would otherwise be accepted
            # and the relaxed I-BH1 gate would PROCEED on hours-old data.
            # Reject when the entity's last_updated is older than
            # DEFAULT_SOC_CLOUD_FALLBACK_MAX_AGE_S (~2 cloud update
            # intervals). Fully-blind (SOC None on all tiers) branch +
            # D2 de-escalation then covers.
            try:
                st = self.hass.states.get(fb_eid) if fb_eid else None
                lu = getattr(st, "last_updated", None) if st is not None else None
                if lu is not None:
                    age = (dt_util.utcnow() - lu).total_seconds()
                    if age > DEFAULT_SOC_CLOUD_FALLBACK_MAX_AGE_S:
                        if self._soc_source_last != "fallback_stale_reject":
                            _LOGGER.warning(
                                "SOC cloud fallback %s stale (age=%.0fs > "
                                "%ds) — refusing to use (fail-safe: "
                                "soc=None).",
                                fb_eid, age,
                                DEFAULT_SOC_CLOUD_FALLBACK_MAX_AGE_S,
                            )
                        self._soc_source_last = "fallback_stale_reject"
                        return None
            except Exception:  # noqa: BLE001
                # Best-effort — if last_updated is unreadable, fall
                # through and let unit + range checks decide.
                pass
            if self._soc_source_last != "cloud_fallback":
                _LOGGER.warning(
                    "SOC primary+LKG unavailable — using cloud fallback %.1f%%",
                    fallback,
                )
            else:
                _LOGGER.debug(
                    "SOC cloud fallback still active: %.1f%%", fallback,
                )
            self._soc_source_last = "cloud_fallback"
            return fallback
        self._soc_source_last = "none"
        return None

    def _check_soc_source_divergence(self, primary: float) -> None:
        """Emit soc_source_divergence anomaly (W-4). Never raises.

        Units vigilance: honor cloud fallback's unit_of_measurement.
        Non-'%' unit OR ~1000x disagreement → WIRING bug, NOT divergence.
        """
        from datetime import timedelta
        from homeassistant.util import dt as dt_util
        from .energy_const import (
            DEFAULT_CLOUD_BATTERY_SOC_FALLBACK_ENTITY,
            DEFAULT_SOC_DIVERGENCE_THRESHOLD_PCT,
        )
        fb_eid = self._get_entity(
            "battery_soc_cloud", DEFAULT_CLOUD_BATTERY_SOC_FALLBACK_ENTITY,
        )
        fallback = self._get_state_float(fb_eid)
        if fallback is None:
            return
        fb_unit = None
        try:
            st = self.hass.states.get(fb_eid) if fb_eid else None
            if st is not None:
                fb_unit = st.attributes.get("unit_of_measurement")
        except Exception:
            fb_unit = None
        if fb_unit is not None and fb_unit not in ("", "%"):
            _LOGGER.warning(
                "SOC WIRING/units mismatch: cloud fallback %s unit=%r; "
                "suppressing divergence anomaly.",
                fb_eid, fb_unit,
            )
            return
        if fallback > 0 and primary > 0 and (
            fallback / primary > 500 or primary / fallback > 500
        ):
            _LOGGER.warning(
                "SOC WIRING/units mismatch: envoy=%.3f cloud=%.3f "
                "(factor-of-1000); suppressing.",
                primary, fallback,
            )
            return
        if abs(primary - fallback) <= DEFAULT_SOC_DIVERGENCE_THRESHOLD_PCT:
            return
        now = dt_util.utcnow()
        if (
            self._last_soc_divergence_at is not None
            and (now - self._last_soc_divergence_at) < timedelta(hours=1)
        ):
            return
        self._last_soc_divergence_at = now
        _LOGGER.warning(
            "SOC divergence: envoy=%.1f cloud=%.1f threshold=%d",
            primary, fallback, DEFAULT_SOC_DIVERGENCE_THRESHOLD_PCT,
        )
        try:
            from ..const import DOMAIN
            from .anomaly_event import (
                AnomalyEvent, AnomalySeverity, AnomalyType, build_context_json,
            )
            db = self.hass.data.get(DOMAIN, {}).get("database")
            if db is None:
                return
            payload = build_context_json(
                source_signal="soc_source_check",
                extra={
                    "primary": primary, "fallback": fallback,
                    "threshold_pct": DEFAULT_SOC_DIVERGENCE_THRESHOLD_PCT,
                },
            )
            evt = AnomalyEvent(
                coordinator="energy",
                type="soc_source_divergence",
                severity=AnomalySeverity.WARNING,
                anomaly_type=AnomalyType.POINT_IN_TIME,
                detected_at=now.isoformat(),
                payload=payload,
            )
            # Fix-up A-MED-3 — track the emit task with a discard
            # done-callback so a failure surfaces at DEBUG and the
            # untracked-task Bug Class does not apply.
            _task = self.hass.async_create_task(db.save_anomaly_event(evt))
            def _discard(t: Any) -> None:  # noqa: E306
                try:
                    exc = t.exception()
                    if exc is not None:
                        _LOGGER.debug(
                            "divergence anomaly save failed: %s", exc,
                        )
                except Exception:  # noqa: BLE001
                    pass
            _task.add_done_callback(_discard)
        except Exception:
            _LOGGER.debug("divergence emit failed (swallowed)", exc_info=True)

    # ------------------------------------------------------------------
    # v5.20.0 D2 — cloud-reliance READ-SIDE observability & telemetry-
    # divergence detection. Distinct from the older W-4 divergence at
    # `_check_soc_source_divergence` (which fires from the primary-Envoy
    # branch of the resolver with a fixed 3-pp threshold + 1h dedup and
    # is coupled to the LKG-stamping side-effect). D2 is called ONCE PER
    # `get_status` RENDER (sensor refresh, hvac_predict, diagnostics —
    # possibly multiple invocations per decision interval; fix-up B-HIGH-1
    # docstring correction). Dwell timers are wall-clock-anchored, so
    # multiple ticks per minute do NOT accelerate the fire — elapsed is
    # measured against the injected `now` (fix-up A-HIGH-2 + A-MED-1).
    # Uses the operator-configured 10-pp + 5-min-dwell + 2-pp-hysteresis
    # policy; NM is per-day latched (fix-up D-MED-1 — the detector calls
    # `_fire_d2_nm` on EVERY confirmed tick, and the date latch dedups to
    # once/day; standing multi-day divergence re-alerts daily). Divergence
    # ABSTAINS (resets dwell only, preserves active state per B-MED-2)
    # when either side is stale/unavailable OR when the cloud SOC age
    # exceeds DEFAULT_SOC_CLOUD_FALLBACK_MAX_AGE_S (fix-up D-HIGH-2 =
    # A-HIGH-1 — one freshness contract with the resolver), OR when this
    # tick's `_soc_source_last` != "envoy" (tier-consistency: only
    # evaluate against what the resolver actually served). Cloud
    # settings-lag is a separate detector with its own dwell + latch.
    # ------------------------------------------------------------------
    def _read_cloud_soc_snapshot(
        self, now: Any = None,
    ) -> tuple[float | None, float | None]:
        """Read the cloud SOC value + its state-age (seconds).

        Returns (value_pct_or_None, age_s_or_None). Abstains on
        unavailable/unknown/non-'%' unit. Age is computed from the
        entity's `last_updated` against the injected `now` (fix-up
        A-HIGH-2: single time snapshot per evaluator). Never raises.
        """
        from homeassistant.util import dt as dt_util
        from .energy_const import DEFAULT_CLOUD_BATTERY_SOC_FALLBACK_ENTITY
        if now is None:
            now = dt_util.utcnow()
        eid = self._get_entity(
            "battery_soc_cloud", DEFAULT_CLOUD_BATTERY_SOC_FALLBACK_ENTITY,
        )
        if not eid:
            return None, None
        try:
            state = self.hass.states.get(eid)
        except Exception:  # noqa: BLE001
            return None, None
        if state is None or state.state in ("unknown", "unavailable"):
            return None, None
        try:
            value = float(state.state)
        except (ValueError, TypeError):
            return None, None
        try:
            uom = state.attributes.get("unit_of_measurement")
        except Exception:  # noqa: BLE001
            uom = None
        if uom is not None and str(uom).strip() not in ("", "%"):
            return None, None
        if not (0.0 <= value <= 100.0):
            return None, None
        age_s: float | None = None
        try:
            lu = getattr(state, "last_updated", None)
            if lu is not None:
                # Fix-up A-MED-1: clamp negative ages to 0 (clock skew /
                # near-simultaneous timestamps must not present as
                # "future" freshness).
                age_s = max(0.0, (now - lu).total_seconds())
        except Exception:  # noqa: BLE001
            age_s = None
        return value, age_s

    def _read_cloud_settings_max_age_s(self, now: Any = None) -> float | None:
        """Return max(now - last_updated) across the three cloud oracle
        settings entities (reserve, storage_mode, charge_from_grid).

        Reads DIRECTLY from the configured cloud-oracle entities
        (`cloud_reserve_oracle` / `cloud_charge_from_grid_oracle` /
        `cloud_storage_mode_oracle`) with the DEFAULT_CLOUD_* constants
        as fallback — the same pattern the divergence detector uses for
        the cloud SOC entity. Does NOT go through `_get_entity(role=
        "write")` because that path returns the LOCAL entity when the
        per-surface failover flag is False (or the cloud oracle key is
        unset), which would silently make this attribute report LOCAL
        Enpower staleness while claiming to observe the cloud.

        Any entity that resolves but is unavailable contributes None
        (skipped from the max). Returns None only when NO cloud oracle
        entity is readable. Never raises.
        """
        from homeassistant.util import dt as dt_util
        from .energy_const import (
            DEFAULT_CLOUD_RESERVE_ORACLE_ENTITY,
            DEFAULT_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY,
            DEFAULT_CLOUD_STORAGE_MODE_ORACLE_ENTITY,
        )
        if now is None:
            now = dt_util.utcnow()
        keys_defaults = (
            ("cloud_reserve_oracle", DEFAULT_CLOUD_RESERVE_ORACLE_ENTITY),
            ("cloud_charge_from_grid_oracle",
             DEFAULT_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY),
            ("cloud_storage_mode_oracle",
             DEFAULT_CLOUD_STORAGE_MODE_ORACLE_ENTITY),
        )
        ages: list[float] = []
        for key, default in keys_defaults:
            eid = self._get_entity(key, default)
            if not eid:
                continue
            try:
                state = self.hass.states.get(eid)
            except Exception:  # noqa: BLE001
                continue
            if state is None or state.state in ("unknown", "unavailable"):
                continue
            try:
                # NM Cycle A A6 (2026-07-20): prefer `last_reported` over
                # `last_updated`. `last_updated` only advances when state or
                # attributes change — a cloud oracle repeatedly reporting the
                # SAME value shows fresh polling but stale `last_updated`,
                # triggering false cloud-lag NM pages. `last_reported` (HA
                # core 2024.8+) advances on every report even if unchanged.
                # Fall back to `last_updated` on older HA cores.
                lu = getattr(state, "last_reported", None)
                if lu is None:
                    lu = getattr(state, "last_updated", None)
                if lu is None:
                    continue
                # Fix-up A-MED-1: clamp negative.
                ages.append(max(0.0, (now - lu).total_seconds()))
            except Exception:  # noqa: BLE001
                continue
        if not ages:
            return None
        return max(ages)

    def _fire_d2_nm(
        self,
        latch_attr: str,
        title: str,
        message: str,
        hazard_type: str,
    ) -> None:
        """Fire NM once per calendar day per (latch_attr) key.

        Latch stored on self as `latch_attr` (ISO date string). Mirrors
        WriteVerifier._maybe_fire_nm per-day-per-key policy. Never
        raises. No-op if the strategy has no coordinator with
        `_send_nm_alert` (unit-test path).

        Fix-up D-CRIT-1: `_coord` is a real backref installed by
        `EnergyCoordinator.__init__` immediately after the write-verifier
        wiring (energy.py:270 region), NOT an invented attribute. The
        previous getattr(self, "_coord", None) or getattr(self,
        "coordinator", None) was a production no-op — BatteryStrategy
        had NEITHER attribute and the send call never happened.
        """
        from homeassistant.util import dt as dt_util
        today = dt_util.utcnow().date().isoformat()
        if getattr(self, latch_attr, None) == today:
            return
        coord = getattr(self, "_coord", None)
        send = getattr(coord, "_send_nm_alert", None) if coord is not None else None
        # Latch the date BEFORE dispatch so a missing NM or a raising
        # dispatch (e.g. MockHass with no async_create_task) does not
        # turn a per-day latch into a per-tick retry storm. The latch
        # semantically means "we tried once today".
        setattr(self, latch_attr, today)
        if send is None:
            return
        try:
            self.hass.async_create_task(
                send(
                    title=title,
                    message=message,
                    severity="warning",
                    hazard_type=hazard_type,
                    location="battery",
                )
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("D2 NM fire failed (swallowed)", exc_info=True)

    def _evaluate_soc_resolution(
        self, primary_soc: float | None, now: Any = None,
    ) -> None:
        """Populate `_d2_*` observability state for the SOC read side.

        Called once per tick from `get_status`. Records:
          - which tier resolved this tick (`_soc_source_last` mapped);
          - the primary/LKG/cloud values + ages that were AVAILABLE this
            tick (regardless of which tier actually served);
          - the max pairwise pp gap between the available tiers;
          - the cloud SOC age.

        This is READ-SIDE observability. It does NOT alter the
        resolver's tier choice. Never raises.
        """
        from homeassistant.util import dt as dt_util
        if now is None:
            now = dt_util.utcnow()
        # Map internal `_soc_source_last` to the planner's names.
        tier_map = {
            "envoy": "primary_envoy",
            "lkg": "lkg",
            # EC-DEGRADED-DATA-POLICY-1 D1.
            "stream": "local_stream",
            "cloud_fallback": "cloud_fallback",
            "none": None,
            "fallback_unit_reject": None,
            "fallback_range_reject": None,
            "fallback_stale_reject": None,
        }
        self._d2_resolver_tier = tier_map.get(self._soc_source_last)
        self._d2_primary_soc = primary_soc if primary_soc is not None else None
        # LKG snapshot
        lkg_val: float | None = None
        lkg_age: float | None = None
        if self._soc_lkg is not None and self._soc_lkg_at is not None:
            try:
                lkg_val = float(self._soc_lkg)
                lkg_age = max(0.0, (now - self._soc_lkg_at).total_seconds())
            except Exception:  # noqa: BLE001
                lkg_val = None
                lkg_age = None
        self._d2_lkg_soc = lkg_val
        self._d2_lkg_age_s = lkg_age
        # Cloud snapshot (abstains on staleness/unit issues per snapshot rules).
        cloud_val, cloud_age = self._read_cloud_soc_snapshot(now=now)
        self._d2_cloud_soc = cloud_val
        self._d2_cloud_soc_age_s = cloud_age
        # Pairwise max pp gap over non-None tier values. D1: the stream
        # value (guards + freshness, trust state ignored) joins the set
        # when the tier is enabled and configured; None otherwise.
        stream_val = self._read_stream_soc(check_trust=False, now=now)
        vals = [
            v for v in (primary_soc, lkg_val, cloud_val, stream_val)
            if v is not None
        ]
        if len(vals) >= 2:
            self._d2_tier_disagreement_pp = round(max(vals) - min(vals), 3)
        else:
            self._d2_tier_disagreement_pp = None

    def _evaluate_soc_divergence(
        self, primary_soc: float | None, now: Any = None,
    ) -> None:
        """D2 SOC cloud-vs-local divergence detector.

        Fires an NM WARNING when BOTH primary Envoy SOC and cloud SOC
        are FRESH AND their absolute pp delta exceeds
        `CONF_SOC_DIVERGENCE_THRESHOLD_PP` for continuous dwell of
        `CONF_SOC_DIVERGENCE_DWELL_MIN` minutes. Clears (alert_active =
        False) when delta drops below (threshold - hysteresis_pp) for
        the same dwell. Fires `_fire_d2_nm` on every confirmed tick;
        the per-day date latch dedups to once/day (fix-up D-MED-1 —
        standing multi-day divergence re-alerts daily; matches
        WriteVerifier._maybe_fire_nm shape).

        ABSTAIN semantics (fix-up B-MED-2, D-HIGH-2, tier-consistency):
        both dwell timers reset AND `_d2_soc_div_active` is preserved
        (blind != resolved) when ANY of:
          - primary_soc is None (envoy dropout),
          - cloud snapshot is None (unit reject / OOR / entity dead),
          - cloud snapshot age > DEFAULT_SOC_CLOUD_FALLBACK_MAX_AGE_S
            (one freshness contract with the resolver — reused constant),
          - this tick's `_soc_source_last` != "envoy" (tier-consistency:
            only compare cloud against a resolver output the decision
            loop actually saw at the primary tier).

        Fix-up D-HIGH-1: separate above/below dwell timers. During
        normal convergence a shared timer seeded by the clear branch
        would instant-fire on the recovery transient (and symmetrically).

        Fix-up B-MED-1: re-reads the cloud snapshot itself against the
        same `now` so it does not depend on instance-var write
        ordering from `_evaluate_soc_resolution`.

        Fix-up B-LOW-1: kill-switch (threshold <= 0) also clears any
        currently-active alert (feature disabled ≠ silently latched
        active).

        `now` (fix-up A-HIGH-2): single time snapshot per call; caller
        may pass to guarantee all three D2 evaluators share the same
        wall-clock. Never raises.
        """
        from datetime import timedelta
        from homeassistant.util import dt as dt_util
        from .energy_const import (
            CONF_SOC_DIVERGENCE_THRESHOLD_PP,
            CONF_SOC_DIVERGENCE_DWELL_MIN,
            CONF_SOC_DIVERGENCE_HYSTERESIS_PP,
            DEFAULT_SOC_CLOUD_FALLBACK_MAX_AGE_S,
        )
        if now is None:
            now = dt_util.utcnow()
        # v5.21.0 fix-up (SECOND OPERATOR ADDITION 2026-07-17) — prefer
        # options-backed instance attr (rung-2), fall back to the rung-1
        # module constant. Kill-switch: threshold <= 0 disables detection.
        threshold = getattr(
            self, "_soc_divergence_threshold_pp",
            CONF_SOC_DIVERGENCE_THRESHOLD_PP,
        )
        if threshold <= 0:
            # Fix-up B-LOW-1: kill-switch also clears active alert.
            self._d2_soc_div_above_first_at = None
            self._d2_soc_div_below_first_at = None
            self._d2_soc_div_last_delta = None
            self._d2_soc_div_active = False
            return
        # Fix-up B-MED-1: re-read cloud snapshot ourselves (do NOT depend
        # on _evaluate_soc_resolution ordering).
        cloud_soc, cloud_age = self._read_cloud_soc_snapshot(now=now)
        # Tier-consistency (D reviewer recommendation): only evaluate
        # divergence when the resolver actually served primary this tick.
        tier_ok = self._soc_source_last == "envoy"
        # Cloud freshness gate (D-HIGH-2 = A-HIGH-1): reuse one freshness
        # contract with the resolver.
        cloud_fresh = (
            cloud_age is not None
            and cloud_age <= DEFAULT_SOC_CLOUD_FALLBACK_MAX_AGE_S
        )
        if (
            primary_soc is None
            or cloud_soc is None
            or not cloud_fresh
            or not tier_ok
        ):
            # Fix-up B-MED-2: reset dwell but PRESERVE active — blind or
            # tier-off is NOT resolution.
            self._d2_soc_div_above_first_at = None
            self._d2_soc_div_below_first_at = None
            self._d2_soc_div_last_delta = None
            return
        delta = abs(primary_soc - cloud_soc)
        self._d2_soc_div_last_delta = round(delta, 3)
        # v5.21.0 fix-up — options-backed dwell (rung-2), fall back to
        # rung-1 constant.
        _dwell_min = getattr(
            self, "_soc_divergence_dwell_min", CONF_SOC_DIVERGENCE_DWELL_MIN,
        )
        dwell = timedelta(minutes=_dwell_min)
        clear_below = threshold - CONF_SOC_DIVERGENCE_HYSTERESIS_PP
        if delta > threshold:
            # Reset the opposite timer (D-HIGH-1: no regime carryover).
            self._d2_soc_div_below_first_at = None
            if self._d2_soc_div_above_first_at is None:
                self._d2_soc_div_above_first_at = now
                return
            elapsed = now - self._d2_soc_div_above_first_at
            if elapsed >= dwell:
                if not self._d2_soc_div_active:
                    self._d2_soc_div_active = True
                    _LOGGER.info(
                        "D2 SOC divergence CONFIRMED after %s: |primary=%.1f "
                        "- cloud=%.1f| = %.1f pp > %d pp",
                        elapsed, primary_soc, cloud_soc, delta, threshold,
                    )
                # Fix-up D-MED-1: fire on EVERY confirmed tick; date
                # latch inside `_fire_d2_nm` dedups to once/day. Standing
                # multi-day divergence then re-alerts daily.
                self._fire_d2_nm(
                    latch_attr="_d2_soc_div_nm_date",
                    title="Battery SOC cloud/local divergence",
                    message=(
                        f"Cloud SOC {cloud_soc:.1f}% vs local Envoy SOC "
                        f"{primary_soc:.1f}% (delta={delta:.1f} pp) for "
                        f">{_dwell_min} min. Threshold "
                        f"{threshold} pp. Cloud/local witness disagreement."
                    ),
                    hazard_type="soc_source_divergence_d2",
                )
        elif delta < clear_below:
            self._d2_soc_div_above_first_at = None
            if self._d2_soc_div_below_first_at is None:
                self._d2_soc_div_below_first_at = now
                return
            elapsed = now - self._d2_soc_div_below_first_at
            if elapsed >= dwell and self._d2_soc_div_active:
                self._d2_soc_div_active = False
                self._d2_soc_div_below_first_at = None
                _LOGGER.info(
                    "D2 SOC divergence CLEARED after %s (delta=%.1f pp < "
                    "%.1f pp)", elapsed, delta, clear_below,
                )
        else:
            # Hysteresis band — neither arm nor clear. Zero both timers
            # so a subsequent regime transition starts fresh.
            self._d2_soc_div_above_first_at = None
            self._d2_soc_div_below_first_at = None

    def _evaluate_cloud_settings_lag(self, now: Any = None) -> None:
        """D2 cloud settings-lag freshness detector.

        Fires NM WARNING when the max age across the three cloud oracle
        write-target entities exceeds `CONF_CLOUD_LAG_ALERT_S` for a
        continuous `CONF_CLOUD_LAG_DWELL_MIN` dwell. Clears when max
        age returns below the alert threshold for the same dwell.
        Per-day date latch on `_d2_cloud_lag_nm_date` dedups NM to
        once/day; standing multi-day lag re-alerts daily (fix-up
        D-MED-1).

        Fix-up D-HIGH-1: split above/below dwell timers to avoid
        regime-carryover instant-fire / instant-clear.

        Kill-switch: CONF_CLOUD_LAG_ALERT_S == 0 disables NM (attribute
        still populated so the observer sees the raw age). Never raises.

        WIGTON-EVSE-EVIQO-1 fix-up (Review B #6): no battery configured →
        no "Enphase cloud settings lag" page (there is no battery whose
        command echo could be stale). Returns before any timer bookkeeping.
        """
        if getattr(self, "_battery_configured", True) is False:
            return
        from datetime import timedelta
        from homeassistant.util import dt as dt_util
        from .energy_const import (
            CONF_CLOUD_LAG_ALERT_S,
            CONF_CLOUD_LAG_DWELL_MIN,
        )
        if now is None:
            now = dt_util.utcnow()
        max_age = self._read_cloud_settings_max_age_s(now=now)
        self._d2_cloud_lag_last_age_s = (
            None if max_age is None else round(max_age, 1)
        )
        # v5.21.0 fix-up (SECOND OPERATOR ADDITION 2026-07-17) — prefer
        # options-backed alert-s (rung-2); fall back to rung-1 constant.
        # Kill-switch semantics preserved: <= 0 disables NM (attribute still
        # populated by the max-age write above).
        _lag_alert_s = getattr(
            self, "_cloud_lag_alert_s", CONF_CLOUD_LAG_ALERT_S,
        )
        if _lag_alert_s <= 0:
            # Kill-switch: reset timers, clear active (feature disabled
            # must not silently latch).
            self._d2_cloud_lag_above_first_at = None
            self._d2_cloud_lag_below_first_at = None
            self._d2_cloud_lag_active = False
            return
        if max_age is None:
            self._d2_cloud_lag_above_first_at = None
            self._d2_cloud_lag_below_first_at = None
            return
        dwell = timedelta(minutes=CONF_CLOUD_LAG_DWELL_MIN)
        if max_age > _lag_alert_s:
            self._d2_cloud_lag_below_first_at = None
            if self._d2_cloud_lag_above_first_at is None:
                self._d2_cloud_lag_above_first_at = now
                return
            elapsed = now - self._d2_cloud_lag_above_first_at
            if elapsed >= dwell:
                if not self._d2_cloud_lag_active:
                    self._d2_cloud_lag_active = True
                    _LOGGER.info(
                        "D2 cloud settings-lag CONFIRMED after %s: max_age="
                        "%.0fs > %ds",
                        elapsed, max_age, _lag_alert_s,
                    )
                # Per-tick fire; date latch dedups (D-MED-1).
                self._fire_d2_nm(
                    latch_attr="_d2_cloud_lag_nm_date",
                    title="Enphase cloud settings lag",
                    message=(
                        f"Cloud oracle settings entities have not updated "
                        f"in {max_age:.0f}s (>{_lag_alert_s}s). "
                        f"Battery command echo may be stale."
                    ),
                    hazard_type="cloud_settings_lag_d2",
                )
        else:
            self._d2_cloud_lag_above_first_at = None
            if self._d2_cloud_lag_below_first_at is None:
                self._d2_cloud_lag_below_first_at = now
                return
            elapsed = now - self._d2_cloud_lag_below_first_at
            if elapsed >= dwell and self._d2_cloud_lag_active:
                self._d2_cloud_lag_active = False
                self._d2_cloud_lag_below_first_at = None
                _LOGGER.info(
                    "D2 cloud settings-lag CLEARED after %s (max_age=%.0fs)",
                    elapsed, max_age,
                )

    # ------------------------------------------------------------------
    # EC-DEGRADED-DATA-POLICY-1 Phase 1 — D1 stream tier helpers.
    # ------------------------------------------------------------------
    def _stream_tier_configured(self) -> bool:
        """Kill switch on AND a stream SOC entity configured."""
        from . import energy_const as _ec
        if not _ec.SOC_STREAM_TIER_ENABLED:
            return False
        stream_eid = self._entities.get("battery_soc_stream")
        if not stream_eid:
            return False
        # Fix-up D2-MED-1: a stream wired to the resolved native SOC entity
        # (e.g. the serial-derived one the options flow never sees) would
        # earn trust instantly and serve a frozen native value past the
        # primary staleness gate → tier disabled, one WARNING.
        if stream_eid == self._entities.get("battery_soc"):
            if not self._stream_same_as_native_warned:
                self._stream_same_as_native_warned = True
                _LOGGER.warning(
                    "SOC stream tier DISABLED: the local battery stream %s is "
                    "the main battery charge sensor itself. Pick a sensor "
                    "from a different integration.", stream_eid,
                )
            return False
        return True

    def _read_stream_soc(
        self, *, check_trust: bool = True, now: Any = None,
    ) -> float | None:
        """Read the stream SOC; None unless EVERY guard holds.

        Guards (fail-closed, any one failing → None): kill switch on;
        entity configured; state numeric, unit exactly ``%``, 0-100; not
        inside the reconnect settle window (D3); fresh per the configured
        freshness mode (per-house max age, D1.2); co-witness live (when
        configured, and MANDATORY in mode "b"). When ``check_trust`` (the
        serving read): trust lapse check (D2), state exactly ``trusted``,
        and the native-referenced slew backstop (D3). The comparison read
        (``check_trust=False``) skips trust, lapse and slew so a real
        divergence still reaches quarantine. Never raises.
        """
        from datetime import timedelta
        from homeassistant.util import dt as dt_util
        from . import energy_const as _ec
        if not self._stream_tier_configured():
            return None
        if now is None:
            now = dt_util.utcnow()
        prev_read_at = self._stream_last_read_at
        prev_value = self._stream_prev_value
        self._stream_last_read_at = now
        # Fix-up D-HIGH-1: `_stream_prev_value` is the last NUMERIC value
        # observed (kept across settle / freshness misses) so arm (b) still
        # sees a jump after a missed read. Junk reads (non-numeric, wrong
        # unit, out of range) are treated like an observed drop (arm (a)).
        eid = self._entities.get("battery_soc_stream")
        try:
            st = self.hass.states.get(eid)
        except Exception:  # noqa: BLE001
            return None
        if st is None or st.state in ("unknown", "unavailable"):
            # D3 settle arm (a): an observed drop. The next numeric read
            # arms the settle window from its `last_changed`.
            self._stream_settle_until = None
            self._stream_settle_anchor = None
            self._stream_seen_unavailable = True
            return None
        try:
            value = float(st.state)
        except (TypeError, ValueError):
            self._stream_seen_unavailable = True
            return None
        try:
            unit = st.attributes.get("unit_of_measurement")
        except Exception:  # noqa: BLE001
            unit = None
        if unit is None or str(unit).strip() != "%":
            self._stream_seen_unavailable = True
            return None
        if not (0.0 <= value <= 100.0):
            self._stream_seen_unavailable = True
            return None
        # D3 reconnect settle. SETTLE <= 0 → never settles (kill switch).
        settle = timedelta(seconds=float(_ec.DEFAULT_SOC_STREAM_RECONNECT_SETTLE_S))
        changed = getattr(st, "last_changed", None)
        if changed is None or getattr(changed, "tzinfo", None) is None:
            changed = now
        until = self._stream_settle_until
        anchor = self._stream_settle_anchor
        if self._stream_seen_unavailable:
            self._stream_seen_unavailable = False
            self._arm_stream_settle(changed, settle)
        elif (
            until is not None
            and anchor is not None
            and anchor < changed < until
        ):
            # Fix-up D-HIGH-1: a further change INSIDE an active settle
            # window (a second, unobserved reconnect) extends the window
            # from that change.
            self._arm_stream_settle(changed, settle, extend=True)
        elif (
            prev_read_at is not None
            and prev_value is not None
            and changed > prev_read_at
            and abs(value - prev_value) > self._soc_slew_bound_pp(
                (changed - prev_read_at).total_seconds(),
            )
        ):
            # Arm (b): a change since the last read with a jump beyond what
            # battery physics allows over that interval (+ margin) = a
            # possible sub-tick reconnect no read observed. Fix-up
            # B-HIGH-1: physics-scaled, so real discharge between 5-min
            # decision reads never arms it.
            self._arm_stream_settle(changed, settle)
        until = self._stream_settle_until
        if until is not None:
            if now < until:
                # Fix-up D-HIGH-1: keep the observed value as "previous"
                # so a later jump is still detected after the window.
                self._stream_prev_value = value
                return None
            self._stream_settle_until = None
            self._stream_settle_anchor = None
        max_age = self._stream_max_age_s
        if max_age is None:
            max_age = _ec.DEFAULT_SOC_STREAM_MAX_AGE_S
        cow_eid = self._entities.get("stream_cowitness")
        if max_age and max_age > 0:
            # Mode "a": HA refreshes `last_reported` per report. A missing
            # / naive stamp is NOT a pass-through here (fail-closed).
            # Fix-up D-HIGH-1: a freshness miss does not null
            # `_stream_prev_value`, so a junk jump right after a missed read
            # (long outages) is still caught by arm (b).
            age = _state_age_s(st, stamp="last_reported")
            if age is None or age > max_age:
                return None
            if cow_eid and not self._stream_cowitness_live(cow_eid):
                return None
        else:
            # Mode "b": freshness = not `unavailable` (the producer expires
            # itself) AND a live co-witness. No co-witness → refuse.
            if not cow_eid or not self._stream_cowitness_live(cow_eid):
                return None
        self._stream_prev_value = value
        if not check_trust:
            return value
        # D2 lapse — in the READ path, because the divergence evaluator
        # abstains while native is down (the outage this bounds).
        lapse_s = _ec.DEFAULT_SOC_STREAM_TRUST_MAX_AGE_S
        if self._soc_stream_trust == "trusted" and lapse_s and lapse_s > 0:
            last_agree = self._stream_last_agree_at
            try:
                lapsed = (
                    last_agree is None
                    or (now - last_agree).total_seconds() > lapse_s
                )
            except Exception:  # noqa: BLE001
                lapsed = True
            if lapsed:
                self._set_stream_trust("unproven", now)
                return None
        if self._soc_stream_trust != "trusted":
            return None
        if not self._stream_within_slew(value, now):
            return None
        return value

    def _arm_stream_settle(
        self, changed: Any, settle: Any, *, extend: bool = False,
    ) -> None:
        """Arm (or extend) the D3 settle window from ``changed``.

        Fix-up D2-LOW-1: extensions are capped at the first anchor of the
        window + 2 x SETTLE, so a fast-moving stream cannot stall forever.
        """
        until = changed + settle
        if extend and self._stream_settle_first is not None:
            until = min(until, self._stream_settle_first + 2 * settle)
        else:
            self._stream_settle_first = changed
        self._stream_settle_until = until
        self._stream_settle_anchor = changed

    def _soc_slew_bound_pp(self, elapsed_s: float) -> float:
        """Max plausible |ΔSOC| in pp over ``elapsed_s`` (D3 envelope).

        rate = max(charge, discharge kW) / capacity kWh x 100 / 3600 pp/s,
        plus DEFAULT_SOC_STREAM_SLEW_MARGIN_PCT. Capacity from the
        configured capacity entity; None / <= 0 → BATTERY_CAPACITY_KWH.
        Shared by the slew backstop and settle arm (b).
        """
        from . import energy_const as _ec
        try:
            cap = self._battery_capacity_kwh()
        except Exception:  # noqa: BLE001
            cap = None
        if cap is None or cap <= 0:
            cap = float(_ec.BATTERY_CAPACITY_KWH)
        rate_kw = max(
            float(_ec.BATTERY_MAX_CHARGE_KW), float(_ec.BATTERY_MAX_DISCHARGE_KW),
        )
        rate_pp_s = rate_kw / cap * 100.0 / 3600.0
        return rate_pp_s * max(0.0, float(elapsed_s)) + float(
            _ec.DEFAULT_SOC_STREAM_SLEW_MARGIN_PCT
        )

    def _stream_within_slew(self, value: float, now: Any) -> bool:
        """D3 coarse physics backstop vs the last NATIVE value.

        Reject when ``|value - native_ref| > rate x elapsed + margin``,
        rate = max(charge, discharge kW) / capacity kWh x 100 / 3600 pp/s.
        Capacity from the configured capacity entity; None / <= 0 → the
        BATTERY_CAPACITY_KWH constant. No native reference this session →
        abstain (the stream cannot be `trusted` without native anyway).
        """
        ref = self._soc_native_last_value
        ref_at = self._soc_native_last_at
        if ref is None or ref_at is None:
            return True
        try:
            elapsed = max(0.0, (now - ref_at).total_seconds())
        except Exception:  # noqa: BLE001
            return False
        bound = self._soc_slew_bound_pp(elapsed)
        if abs(value - ref) > bound:
            _LOGGER.debug(
                "SOC stream %.1f outside slew bound %.2f pp of native %.1f "
                "(%.0fs ago) — refused", value, bound, ref, elapsed,
            )
            return False
        return True

    def _stream_cowitness_live(self, eid: str) -> bool:
        """Co-witness changed (``last_updated``) within the max age."""
        from . import energy_const as _ec
        try:
            st = self.hass.states.get(eid)
        except Exception:  # noqa: BLE001
            return False
        if st is None or st.state in ("unknown", "unavailable"):
            return False
        age = _state_age_s(st, stamp="last_updated")
        if age is None:
            return False
        return age <= _ec.DEFAULT_SOC_STREAM_COWITNESS_MAX_AGE_S

    def stream_trust_state(self) -> str:
        """D5 attr: ``unproven`` / ``trusted`` / ``quarantined`` / ``disabled``."""
        if not self._stream_tier_configured():
            return "disabled"
        return self._soc_stream_trust

    def stream_trust_diag_attrs(self) -> dict[str, Any]:
        """EC-SOURCE-FAILOVER D1.2 stuck-unproven diagnostics (attrs only).

        ``stream_unproven_since``: ISO time the stream last entered
        ``unproven`` (None when not unproven / tier not configured).
        ``stream_unproven_native_fresh_s``: seconds it has stayed
        ``unproven`` while native was fresh (0 otherwise).
        """
        if (
            not self._stream_tier_configured()
            or self._soc_stream_trust != "unproven"
        ):
            return {
                "stream_unproven_since": None,
                "stream_unproven_native_fresh_s": 0,
            }
        since = self._stream_unproven_since
        return {
            "stream_unproven_since": (
                since.isoformat() if since is not None else None
            ),
            "stream_unproven_native_fresh_s": round(
                float(self._stream_unproven_native_fresh_s), 1,
            ),
        }

    def _set_stream_trust(self, state: str, now: Any) -> None:
        """Transition the trust state; event-save on every transition."""
        if state == self._soc_stream_trust:
            return
        self._soc_stream_trust = state
        self._soc_stream_trust_since = now
        # D2 diagnostics: entering/leaving `unproven` resets the counters.
        self._stream_unproven_since = now if state == "unproven" else None
        self._stream_unproven_native_fresh_s = 0.0
        self._stream_unproven_acc_at = None
        if state != "trusted":
            self._stream_agree_count = 0
        _LOGGER.warning(
            "SOC stream tier trust -> %s (last |native-stream|=%s pp)",
            state, self._stream_last_delta,
        )
        self._request_state_save()

    def _request_state_save(self) -> None:
        """Event-save the EC energy state (R2-3). Never raises."""
        coord = getattr(self, "_coord", None)
        save = getattr(coord, "_save_evse_state", None) if coord else None
        if save is None:
            return
        try:
            self.hass.async_create_task(save())
        except Exception:  # noqa: BLE001
            _LOGGER.debug("EC state event-save failed (swallowed)", exc_info=True)

    def _evaluate_stream_divergence(self, now: Any = None) -> None:
        """D1 — native-vs-stream divergence → quarantine / recovery.

        Compares only when native AND stream are both fresh this call;
        otherwise abstains and keeps its state. A compared sample counts
        only if >= DEFAULT_SOC_STREAM_COMPARE_MIN_SPACING_S after the
        previous one (R2-5). Never raises.
        """
        from homeassistant.util import dt as dt_util
        from . import energy_const as _ec
        if now is None:
            now = dt_util.utcnow()
        if not self._stream_tier_configured():
            return
        native = self._read_fresh_float(
            self._get_entity("battery_soc"),
            _ec.DEFAULT_BATTERY_SOC_PRIMARY_MAX_AGE_S,
            stamp="last_reported",
        )
        # D2 stuck-unproven diagnostic: accumulate seconds `unproven` while
        # native is fresh (the window in which trust COULD have earned).
        if self._soc_stream_trust == "unproven":
            if self._stream_unproven_since is None:
                self._stream_unproven_since = now
            if native is not None:
                acc_at = self._stream_unproven_acc_at
                if acc_at is not None:
                    try:
                        self._stream_unproven_native_fresh_s += max(
                            0.0, (now - acc_at).total_seconds(),
                        )
                    except Exception:  # noqa: BLE001
                        pass
                self._stream_unproven_acc_at = now
            else:
                self._stream_unproven_acc_at = None
        stream = self._read_stream_soc(check_trust=False, now=now)
        if native is None or stream is None:
            return
        last = self._stream_last_compared_at
        if last is not None:
            try:
                if (now - last).total_seconds() < (
                    _ec.DEFAULT_SOC_STREAM_COMPARE_MIN_SPACING_S
                ):
                    return
            except Exception:  # noqa: BLE001
                pass
        self._stream_last_compared_at = now
        delta = abs(native - stream)
        self._stream_last_delta = round(delta, 3)
        ticks = int(_ec.DEFAULT_SOC_STREAM_QUARANTINE_TICKS)
        if delta > _ec.DEFAULT_SOC_DIVERGENCE_THRESHOLD_PCT:
            self._stream_div_count += 1
            self._stream_agree_count = 0
            if (
                self._stream_div_count >= ticks
                and self._soc_stream_trust != "quarantined"
            ):
                self._set_stream_trust("quarantined", now)
                self._fire_d2_nm(
                    latch_attr="_d1_stream_div_nm_date",
                    title="Battery stream reading quarantined",
                    message=(
                        f"Local second-source battery level {stream:.0f}% "
                        f"disagrees with the Envoy {native:.0f}% (by "
                        f"{delta:.1f} pp). URA stopped using it until they "
                        f"agree."
                    ),
                    hazard_type="soc_stream_divergence",
                )
        else:
            self._stream_agree_count += 1
            self._stream_div_count = 0
            self._stream_last_agree_at = now
            earn = int(_ec.DEFAULT_SOC_STREAM_TRUST_EARN_SAMPLES)
            if self._soc_stream_trust == "quarantined":
                # D2.5: leaving quarantine goes through `unproven` (count
                # reset by the transition), so recovery needs the same N
                # fresh agreements as the first earn — never easier.
                if self._stream_agree_count >= ticks:
                    self._set_stream_trust("unproven", now)
            elif (
                self._soc_stream_trust == "unproven"
                and self._stream_agree_count >= earn
            ):
                self._set_stream_trust("trusted", now)

    def get_stream_trust_snapshot(self) -> dict[str, Any]:
        """Persisted blob for `battery_soc_stream_trust`."""
        since = self._soc_stream_trust_since
        return {
            "state": self._soc_stream_trust,
            "since_iso": since.isoformat() if since is not None else None,
        }

    def restore_stream_trust_snapshot(self, snap: Any) -> None:
        """Restore (EC-SOURCE-FAILOVER D2.2): persisted ``trusted`` →
        ``unproven`` (trust is re-earned after every restart);
        ``quarantined`` → ``quarantined``; ``unproven`` → ``unproven``;
        anything unreadable keeps the init value (``unproven``)."""
        try:
            state = snap.get("state") if isinstance(snap, dict) else None
        except Exception:  # noqa: BLE001
            state = None
        if state not in ("trusted", "quarantined", "unproven"):
            return
        if state == "trusted":
            state = "unproven"
        self._soc_stream_trust = state
        try:
            from homeassistant.util import dt as dt_util
            iso = snap.get("since_iso")
            self._soc_stream_trust_since = (
                dt_util.parse_datetime(iso) if iso else None
            )
        except Exception:  # noqa: BLE001
            self._soc_stream_trust_since = None

    # ------------------------------------------------------------------
    # EC-DEGRADED-DATA-POLICY-1 Phase 1 — D4 page before a boundary.
    # ------------------------------------------------------------------
    def get_page_latch_snapshot(self) -> dict[str, Any]:
        """Persisted blob for `ec_untrusted_page_latch`."""
        return {
            "soc": self._untrusted_page_boundary_iso,
            "cfg_unknown": self._cfg_unknown_page_boundary_iso,
        }

    def restore_page_latch_snapshot(self, snap: Any) -> None:
        if not isinstance(snap, dict):
            return
        soc = snap.get("soc")
        cfg = snap.get("cfg_unknown")
        if isinstance(soc, str) and soc:
            self._untrusted_page_boundary_iso = soc
        if isinstance(cfg, str) and cfg:
            self._cfg_unknown_page_boundary_iso = cfg

    def _send_boundary_page(
        self,
        latch_attr: str,
        latch_value: str,
        title: str,
        message: str,
        hazard_type: str,
    ) -> bool:
        """Send one NM page per latch value (severity high).

        Latch-before-dispatch (a failed send cannot storm) and event-save
        so a restart does not re-page the same boundary. Returns True when
        a page was attempted on this call. Never raises.
        """
        if getattr(self, latch_attr, None) == latch_value:
            return False
        setattr(self, latch_attr, latch_value)
        self._request_state_save()
        _LOGGER.warning("EC page: %s — %s", title, message)
        coord = getattr(self, "_coord", None)
        send = getattr(coord, "_send_nm_alert", None) if coord else None
        if send is None:
            return True
        try:
            self.hass.async_create_task(
                send(
                    title=title,
                    message=message,
                    severity="high",
                    hazard_type=hazard_type,
                    location="battery",
                )
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("EC boundary page failed (swallowed)", exc_info=True)
        return True

    def _evaluate_untrusted_boundary_page(
        self, now: datetime, tou_period: str,
    ) -> None:
        """D4 — page the operator before a higher-rate boundary when SOC
        has been untrusted for >= the dwell. A side effect only: it never
        changes the decision dict (R2-12). Fires in observation mode too
        (advice to a human, not actuation — C1-7). Never raises.
        """
        from . import energy_const as _ec
        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 D1: no battery → no "Battery level unknown"
            # page; return BEFORE the dwell bookkeeping.
            return
        try:
            if soc_tier_trusted(self._tick_soc_source):
                self._untrusted_since = None
                return
            if self._untrusted_since is None:
                self._untrusted_since = now
            lead = int(_ec.DEFAULT_SOC_UNTRUSTED_PAGE_LEAD_MIN)
            if lead <= 0 or tou_period == "peak":
                return
            boundary, period_name, mins = self._attain_target_boundary(
                now, tou_period,
            )
            if boundary is None or mins is None:
                return
            dwell_s = (now - self._untrusted_since).total_seconds()
            if dwell_s < int(_ec.DEFAULT_SOC_UNTRUSTED_PAGE_DWELL_MIN) * 60:
                return
            if mins > lead:
                return
            cloud_note = (
                ", cloud reading only"
                if self._tick_soc_source == "cloud_fallback" else ""
            )
            if self._soc_lkg is not None and self._soc_lkg_at is not None:
                try:
                    from homeassistant.util import dt as dt_util
                    _at = dt_util.as_local(self._soc_lkg_at).strftime("%H:%M")
                except Exception:  # noqa: BLE001
                    _at = "unknown time"
                last = f"Last trusted reading {self._soc_lkg:.0f}% at {_at}."
            else:
                last = "No trusted reading is on record."
            message = (
                f"Battery level is unknown (Envoy offline{cloud_note}) "
                f"{mins} min before the {boundary.strftime('%H:%M')} "
                f"higher-rate period. {last} URA is holding and will not "
                f"grid-charge. Charge by hand if needed."
            )
            self._send_boundary_page(
                "_untrusted_page_boundary_iso",
                boundary.isoformat(),
                "Battery level unknown before rate change",
                message,
                "battery_soc_unknown_before_boundary",
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("D4 page evaluate failed (swallowed)", exc_info=True)

    def page_cfg_unknown_forced(
        self, now: datetime, tou_period: str | None, held_evse: list[str],
    ) -> bool:
        """R2-8 discharge page: the grid-charge switch has read unknown
        while URA's ledger says ON, so EVs are held as `breaker`. One page
        per upcoming boundary (date when no boundary). Called by the
        coordinator chokepoint once the dwell has elapsed. Never raises.
        """
        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 D1: no battery → no grid-charge switch page.
            return False
        try:
            boundary = None
            if tou_period is not None:
                boundary, _p, _m = self._attain_target_boundary(now, tou_period)
            key = boundary.isoformat() if boundary is not None else (
                now.date().isoformat()
            )
            message = (
                "The battery grid-charge switch is not reporting, and URA's "
                "last command turned it on. Car charging "
                f"({', '.join(sorted(held_evse))}) is held to protect the "
                "main breaker. Check the battery app; turn grid charge off "
                "there if it should be off."
            )
            return self._send_boundary_page(
                "_cfg_unknown_page_boundary_iso",
                key,
                "Grid-charge switch not reporting",
                message,
                "battery_cfg_unknown_ev_held",
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("R2-8 page failed (swallowed)", exc_info=True)
            return False

    def _arb_release_refused_ids(self) -> list[str]:
        """D5: EVSE ids whose arbitrage release is currently refused on an
        untrusted tier (the pool's D2a refusal clock). Never raises."""
        try:
            ev = getattr(getattr(self, "_coord", None), "_ev", None)
            since = getattr(ev, "_arb_release_refused_since", None)
            return sorted(since) if isinstance(since, dict) else []
        except Exception:  # noqa: BLE001
            return []

    def _soc_resolution_attrs(self) -> dict[str, Any]:
        """Return the `soc_resolution` attribute block for `get_status`.

        Distinct namespace from write-verify's command_trail (which owns
        the WRITE side); this block is READ-side only.
        """
        return {
            "tier": self._d2_resolver_tier,
            "tier_disagreement_pp": self._d2_tier_disagreement_pp,
            "primary_envoy_soc": self._d2_primary_soc,
            "lkg_soc": self._d2_lkg_soc,
            "lkg_age_s": (
                None if self._d2_lkg_age_s is None
                else round(self._d2_lkg_age_s, 1)
            ),
            "cloud_soc": self._d2_cloud_soc,
            "cloud_soc_age_s": (
                None if self._d2_cloud_soc_age_s is None
                else round(self._d2_cloud_soc_age_s, 1)
            ),
            "divergence_pp": self._d2_soc_div_last_delta,
            "divergence_active": self._d2_soc_div_active,
            "cloud_settings_lag_s": self._d2_cloud_lag_last_age_s,
            "cloud_settings_lag_active": self._d2_cloud_lag_active,
        }

    @property
    def solar_production(self) -> float | None:
        """Current solar production in watts. None if envoy not configured."""
        return self._get_state_float(self._get_entity("solar_production"))

    @property
    def net_power(self) -> float | None:
        """Net power consumption (positive=importing, negative=exporting).

        None if envoy not configured.
        """
        return self._get_state_float(self._get_entity("net_power"))

    @property
    def battery_power(self) -> float | None:
        """Battery power (positive=charging, negative=discharging).

        The new Envoy ``current_battery_discharge`` sensor uses the opposite
        sign convention (positive=discharging), so we negate it here to keep
        the rest of the codebase consistent.

        UNITS: returned as-is from the underlying entity (some Envoy installs
        report W, newer ones report kW). For unit-correct math, use
        :py:attr:`battery_power_w` instead. This raw value is what's shown on
        the strategy sensor display for backward compatibility.
        """
        raw = self._get_state_float(self._get_entity("battery_power"))
        return -raw if raw is not None else None

    @property
    def battery_power_w(self) -> float | None:
        """Battery power normalized to W (positive=charging, negative=discharging).

        v4.3.4 fix: reads the underlying entity's ``unit_of_measurement``
        attribute and multiplies by 1000 if the entity reports in kW.

        ENVOY-PRODUCTION-STALE-1 D4-D producer: a frozen CT older than
        DEFAULT_BATTERY_POWER_MAX_AGE_S returns None. `_effective_import_kw`
        already treats battery_power=None as "battery charge = 0"
        (documented fail-safe there — the guard cannot be uncapped by a
        sensor dropout), so develop's breaker-path behavior on stale-CT
        is preserved (same treatment as raw-unavailable). Downstream
        drain-actions consumers receive None → the caller computes
        `battery_power_unknown=True` at the D4-D call sites, and the
        drain function HOLDS existing pauses via the `battery_ok` gate.

        Returns None if entity is missing/unavailable OR stale.
        """
        from .energy_const import DEFAULT_BATTERY_POWER_MAX_AGE_S
        raw = self._read_fresh_power_w(
            "battery_power",
            DEFAULT_BATTERY_POWER_MAX_AGE_S,
            stamp="last_reported",
        )
        return -raw if raw is not None else None

    def _read_power_w(self, entity_key: str) -> float | None:
        """Generic power reader normalized to W.

        v4.5.0 unit-consistency sweep: same pattern as battery_power_w but
        without the sign flip. Reads the entity, checks unit_of_measurement,
        scales kW → W if needed. Returns None if entity unavailable.

        Why this matters: callers that previously did `value / 1000.0` to
        convert "Envoy watts" → kW silently break when newer Envoy firmware
        reports the same sensor in kW (the value gets divided again).
        """
        eid = self._get_entity(entity_key)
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

    # ------------------------------------------------------------------
    # ENVOY-PRODUCTION-STALE-1 — thin fresh-read wrappers over
    # `_read_power_w` and `_get_state_float`. Return None if the entity
    # is missing/unavailable OR its `stamp` age exceeds max_age_s.
    # Kill-switch: max_age_s <= 0 disables the staleness gate.
    # `age is None` (naive/missing stamp) is treated as pass-through —
    # the D-OBS surface flags it as `missing` for operator visibility.
    # ------------------------------------------------------------------
    def _read_fresh_power_w(
        self,
        entity_key: str,
        max_age_s: float,
        *,
        stamp: str = "last_reported",
    ):
        """Fresh-only variant of :meth:`_read_power_w`."""
        eid = self._get_entity(entity_key)
        if eid is None:
            return None
        try:
            state = self.hass.states.get(eid)
        except Exception:  # noqa: BLE001
            return None
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        if max_age_s and max_age_s > 0:
            age = _state_age_s(state, stamp=stamp)
            if age is not None and age > max_age_s:
                return None
        try:
            value = float(state.state)
        except (ValueError, TypeError):
            return None
        uom = state.attributes.get("unit_of_measurement", "")
        if uom in ("kW", "kw"):
            value *= 1000.0
        return value

    def _read_fresh_float(
        self,
        entity_id,
        max_age_s: float,
        *,
        stamp: str = "last_reported",
    ):
        """Fresh-only variant of :meth:`_get_state_float`."""
        if entity_id is None:
            return None
        try:
            state = self.hass.states.get(entity_id)
        except Exception:  # noqa: BLE001
            return None
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        if max_age_s and max_age_s > 0:
            age = _state_age_s(state, stamp=stamp)
            if age is not None and age > max_age_s:
                return None
        try:
            return float(state.state)
        except (ValueError, TypeError):
            return None


    @property
    def solar_production_w(self) -> float | None:
        """Solar production normalized to W (always).

        v4.5.0: replaces direct reads of ``solar_production`` for any math
        that assumes a specific unit. Production code should use this
        property + a single `/1000.0` step at the kW boundary, never read
        the raw sensor and assume W.

        LKG wave 1 D2: on every healthy read (result is not None), stamp
        the LKG value + timestamp so `solar_production_w_envelope()` can
        bound production during an Envoy blind window. This is a RAM
        write per tick; persistence piggybacks on the EC persist path
        (`save_energy_state("solar_production_w_lkg", ...)`), zero new
        DB writers.
        """
        # ENVOY-PRODUCTION-STALE-1 D3: staleness gate. A frozen solar CT
        # (stamp older than DEFAULT_SOLAR_PRODUCTION_MAX_AGE_S) returns
        # None → LKG envelope engages via `solar_production_w_envelope()`.
        # This is the original 16.5-hour frozen-solar-read ask.
        from .energy_const import DEFAULT_SOLAR_PRODUCTION_MAX_AGE_S
        val = self._read_fresh_power_w(
            "solar_production",
            DEFAULT_SOLAR_PRODUCTION_MAX_AGE_S,
            stamp="last_reported",
        )
        if val is not None:
            try:
                from homeassistant.util import dt as dt_util
                self._solar_prod_lkg_w = float(val)
                self._solar_prod_lkg_at = dt_util.utcnow()
                self._solar_prod_source_last = "envoy"
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "solar LKG stamp failed (swallowed)", exc_info=True,
                )
        return val

    @property
    def net_power_w(self) -> float | None:
        """Net power consumption normalized to W (positive=importing).

        v4.5.0: replaces direct reads of ``net_power`` for unit-sensitive
        math (grid_import_cap thresholding, peak-import accounting, billing
        accumulator). Older callers that survived only because the user's
        Envoy reported W are now safe across kW/W firmware variants.
        """
        return self._read_power_w("net_power")

    @property
    def current_storage_mode(self) -> str | None:
        """Current Enpower storage mode.

        Fix-up A-HIGH-1 (2026-07-13): read from the WRITE leg so the
        command-state read is coherent with what URA is actually driving
        (W-5). Under cloud-first writes, the cloud select's label
        vocabulary ("Self-Consumption"/"Savings"/"Full Backup") is
        normalized to the local vocab via STORAGE_MODE_CLOUD_TO_LOCAL
        so downstream comparisons (mode != current_mode in `_result`)
        remain apples-to-apples. Gives storage_mode the same self-heal
        behavior as cfg (H1 addendum), since the intent-vs-observed
        divergence is now visible.
        """
        from .energy_const import STORAGE_MODE_CLOUD_TO_LOCAL
        raw = self._get_state_str(
            self._get_entity(
                "storage_mode", DEFAULT_STORAGE_MODE_ENTITY, role="write",
            )
        )
        if raw is None:
            return None
        # Cloud label → local vocab if applicable; passthrough otherwise.
        return STORAGE_MODE_CLOUD_TO_LOCAL.get(raw, raw)

    @property
    def grid_connected(self) -> bool:
        """Whether grid is connected."""
        result = self._get_state_bool(
            self._get_entity("grid_enabled", DEFAULT_GRID_ENABLED_ENTITY)
        )
        return result if result is not None else True

    @property
    def solcast_today(self) -> float | None:
        """Solcast forecast for today in kWh."""
        return self._get_state_float(
            self._get_entity("solcast_today", DEFAULT_SOLCAST_TODAY_ENTITY)
        )

    @property
    def solcast_remaining(self) -> float | None:
        """Solcast remaining forecast for today in kWh."""
        return self._get_state_float(
            self._get_entity("solcast_remaining", DEFAULT_SOLCAST_REMAINING_ENTITY)
        )

    @property
    def solcast_tomorrow(self) -> float | None:
        """Solcast forecast for tomorrow in kWh."""
        return self._get_state_float(
            self._get_entity("solcast_tomorrow", DEFAULT_SOLCAST_TOMORROW_ENTITY)
        )

    @property
    def solcast_day_3(self) -> float | None:
        """v4.5.0 D3: Solcast forecast for D+2 (day-after-tomorrow) in kWh.

        Solcast's `forecast_day_3` sensor is 1-indexed including today,
        i.e. "the third day starting today" == D+2. None when the entity
        isn't configured (multi-day horizon disabled or no Solcast subscription).
        """
        eid = self._solcast_day_3_entity or self._get_entity("solcast_day_3")
        return self._get_state_float(eid)

    def classify_tomorrow_solar(self) -> str:
        """Classify tomorrow's solar forecast using per-month thresholds.

        Same logic as classify_solar_day() but reads the tomorrow entity
        and uses tomorrow's month for threshold lookup.
        """
        forecast = self.solcast_tomorrow
        if forecast is None:
            return "unknown"

        if self._solar_classification_mode == "custom" and self._custom_solar_thresholds:
            for classification, threshold in sorted(
                self._custom_solar_thresholds.items(),
                key=lambda x: x[1],
                reverse=True,
            ):
                if forecast >= threshold:
                    return classification
            return "very_poor"

        from homeassistant.util import dt as dt_util
        from datetime import timedelta
        tomorrow = (dt_util.now() + timedelta(days=1)).month
        p25, p50, p75 = SOLAR_MONTHLY_THRESHOLDS.get(tomorrow, (50.0, 80.0, 100.0))
        if forecast >= p75:
            return "excellent"
        if forecast >= p50:
            return "good"
        if forecast >= p25:
            return "moderate"
        return "poor"

    # EC-SOC-LADDER-FULL-WIRING-1 (#1): the ordered classes the cross-field
    # validator monotonises (`validate_threshold_ladder` invariant #1).
    # `unknown` is a sentinel the validator does NOT order — floored only.
    _DRAIN_LADDER_ORDER: tuple[str, ...] = (
        "excellent", "good", "moderate", "poor", "very_poor",
    )

    def _effective_drain_targets(self) -> dict[str, int]:
        """Return the EFFECTIVE drain targets the strategy acts on.

        EC-SOC-LADDER-FULL-WIRING-1 (#1, detect-AND-clamp):
        - ordered classes: cumulative max anchored at reserve_soc
          (`eff[c] = max(reserve, raw[c], eff[prev])`) — raises only;
        - `unknown` / any stray key: `max(reserve, raw)` — floored, NOT
          monotonised, NOT dropped;
        - capped at 100.
        `self._drain_targets` stays RAW (operator values; the validator and
        the `threshold_ladder_violation` anomaly read it — writing effective
        values back would swallow detection). Identity on a valid ladder.
        """
        reserve = int(self.reserve_soc)
        raw = self._drain_targets
        eff: dict[str, int] = {}
        prev = reserve
        for cls in self._DRAIN_LADDER_ORDER:
            # A class absent from the dict (ctor always seeds all five;
            # only hand-built dicts are sparse) neither joins the chain
            # nor raises it — mirrors the validator's `.get(c, 0)` and
            # keeps the lookup fallback (`unknown` default) unchanged.
            if cls not in raw:
                continue
            prev = min(100, max(reserve, int(raw[cls]), prev))
            eff[cls] = prev
        for cls, val in raw.items():
            if cls not in eff:
                eff[cls] = min(100, max(reserve, int(val)))
        if "unknown" not in eff:
            eff["unknown"] = min(100, max(reserve, DEFAULT_OFFPEAK_DRAIN_UNKNOWN))
        return eff

    def _get_offpeak_drain_target(self, tomorrow_class: str) -> int:
        """Get the EFFECTIVE SOC drain target for `tomorrow_class`.

        Single decision seam for invariant #1 — every drain consumer
        (`_drain_target_for` → emitter / DP stamp / release floor / pool)
        routes here. Never below reserve_soc, monotone across classes.
        """
        eff = self._effective_drain_targets()
        if tomorrow_class in eff:
            return eff[tomorrow_class]
        return min(100, max(int(self.reserve_soc), DEFAULT_OFFPEAK_DRAIN_UNKNOWN))

    def _drain_target_for(self, now: datetime) -> int:
        """Single source of truth for the peak-anchored drain target INCLUDING
        the multi-day-horizon conservative max.

        DRAIN-TARGET-DAY-STALENESS-1 (H-1): replaces the two open-coded
        max() copies previously in the accessor and the emitter. Every
        drain-target consumer — accessor, emitter drain-fallback branch,
        `_threshold_position`, `_next_action_estimate` — routes through
        this helper. Do NOT open-code a second dict lookup or a second
        max() elsewhere; that reintroduces the Bug-Class-#53 drift
        surface this helper closes.

        Peak-anchored: uses `_resolve_target_day(now)` (day of next
        high-rate transition), NOT `classify_tomorrow_solar()`. Under
        multi-day horizon the max is `max(d1, classify_solar_day_n(
        offset+1))` — re-paired against the resolver's target day, not
        hardcoded calendar D+2.
        """
        d1_class, d1_offset = self._resolve_target_day(now)
        d1_target = self._get_offpeak_drain_target(d1_class)
        if not self._multi_day_horizon_enabled:
            return d1_target
        try:
            # CF-8 (LOW): the classify_* methods now accept `now=` for
            # wall-clock-seam anchoring on month arithmetic. Kept as a
            # POSITIONAL call here to preserve backwards-compatibility
            # with existing monkeypatched fixtures that stub
            # `classify_solar_day_n = lambda n: ...` (one-arg). The
            # month-drift risk here is bounded — the accessor caller
            # already re-derives every strategy tick.
            d2_class = self.classify_solar_day_n(d1_offset + 1)
        except Exception:  # noqa: BLE001
            return d1_target
        d2_target = self._get_offpeak_drain_target(d2_class)
        return max(d1_target, d2_target)

    def current_offpeak_drain_target(self, now: datetime | None = None) -> int:
        """Return the applicable off-peak drain target for `now`.

        DRAIN-TARGET-DAY-STALENESS-1: peak-anchored — the class driving
        the target is the class of the day of the next high-rate
        transition (governing authority `ENERGY_COORDINATOR_MANUAL.md`
        §2.2 discharge-floor semantics). Delegates to `_drain_target_for`
        (single source of truth incl. multi-day-horizon conservative
        max). Prior behavior read `classify_tomorrow_solar()` — calendar
        D+1 — which mis-selected today's target for the ~17 wall-clock
        hours between midnight and the peak boundary on class-disagreement
        days (probe: 37.4% of days). Emitter (`_get_off_peak_decision`
        drain-fallback branch) uses the same helper; the two floors
        (static reserve vs live drain target) stay reconciled.
        """
        if now is None:
            from homeassistant.util import dt as dt_util
            now = dt_util.now()
        return self._drain_target_for(now)

    def _safe_current_offpeak_drain_target(self, now: datetime | None) -> int | None:
        """CF-9 (LOW B6) — get_status render-time guard.

        Wraps `current_offpeak_drain_target` so a classify_* raise inside
        the shared helper doesn't kill the whole strategy sensor render.
        Returns None on failure (sensor renders `None`; downstream
        consumers already tolerate `None` for a boot-transient window).
        Do NOT call this on the decision path — decisions must observe
        the raise.
        """
        try:
            return self.current_offpeak_drain_target(now)
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "get_status: current_offpeak_drain_target raised "
                "(swallowed for render)", exc_info=True,
            )
            return None

    def current_park_floor(self) -> int | None:
        """Return the floor the battery is actually parking at RIGHT NOW.

        EV dead-band fix-up (A-HIGH-1 / B-H3 / D-HIGH-2 convergent finding):
        the parallel `current_offpeak_drain_target()` accessor mirrors only
        the drain-target fallback path. The real emitter can park HIGHER via:
          - inclement `partial_hold` clamp `max(drain_target, effective_reserve)`
          - arbitrage/attain paths pinned to `peak_buffer_target`
          - EVSE-battery-hold overlay `max(existing, hold_soc)`

        Fix 1 (single-writer-per-tick) semantic: reads the EFFECTIVE
        post-overlay ledger `_last_reserve_level`, which is the value the
        Enphase hardware is (or will be) commanded to. This is the
        "what the battery is parking at" truth. The pre-overlay strategy
        desired is available as `_last_reserve_level_desired` for
        diagnostics; consumers of the release floor MUST use the effective
        value because releasing another EV against a lower "desired" floor
        would defeat the standing hold.
        Boot fallback: the drain-target accessor; final fallback: static
        `reserve_soc`.
        """
        if self._last_reserve_level is not None:
            return int(self._last_reserve_level)
        try:
            return int(self.current_offpeak_drain_target())
        except Exception:  # noqa: BLE001
            return int(self.reserve_soc) if self.reserve_soc is not None else None

    def _read_current_commanded_reserve(self) -> int | None:
        """Read the CLOUD-side commanded reserve (the write-leg oracle).

        Rider (2026-07-13): backs the `current_commanded_reserve` display
        attr. Uses `_get_entity(role="write")` so this always reads the
        WRITE LEG — cloud when cloud-first routing is active; local only
        when the surface has coherently DEMOTED to local writes (explicit
        blank / failover off), in which case local IS the commanded value
        (review R-LOW-1 precision: the invariant is same-leg-as-writes,
        not never-local). None-safe when unavailable/unknown.
        """
        try:
            from .energy_const import DEFAULT_RESERVE_SOC_ENTITY
            eid = self._get_entity(
                "reserve_soc_number",
                DEFAULT_RESERVE_SOC_ENTITY,
                role="write",
            )
            v = self._get_state_float(eid)
            if v is None:
                return None
            return int(round(v))
        except Exception:  # noqa: BLE001
            return None

    def classify_solar_day_n(self, days_ahead: int, now: datetime | None = None) -> str:
        """v4.5.0 D3: classify the solar forecast for `days_ahead` from today.

        Reads the appropriate Solcast entity:
            days_ahead == 0 → today's entity (classify_solar_day)
            days_ahead == 1 → tomorrow's entity (classify_tomorrow_solar)
            days_ahead == 2 → solcast_day_3 entity (D+2)
        Uses per-month percentile thresholds keyed on the *target day's*
        month, so a forecast that crosses a month boundary uses correct
        thresholds. Returns "unknown" if the underlying entity is not
        configured or unavailable.
        """
        # CF-8 (LOW B5/B7/D-LOW-1): threaded `now` for wall-clock-seam
        # anchoring on multi-day month arithmetic. Boot-only callers that
        # do NOT have a `now` retain the legacy `dt_util.now()` fallback
        # inline below.
        if days_ahead <= 0:
            return self.classify_solar_day(now=now)
        if days_ahead == 1:
            return self.classify_tomorrow_solar()
        if days_ahead != 2:
            # v4.5.0 only supports D+2; deeper horizons fall back to D+1.
            # Plan defers further-out (D+3+) to v4.6.x advanced topics.
            return self.classify_tomorrow_solar()

        forecast = self.solcast_day_3
        if forecast is None:
            return "unknown"

        if (
            self._solar_classification_mode == "custom"
            and self._custom_solar_thresholds
        ):
            for classification, threshold in sorted(
                self._custom_solar_thresholds.items(),
                key=lambda x: x[1],
                reverse=True,
            ):
                if forecast >= threshold:
                    return classification
            return "very_poor"

        from homeassistant.util import dt as dt_util
        _base = now if now is not None else dt_util.now()
        target = (_base + timedelta(days=days_ahead)).month
        p25, p50, p75 = SOLAR_MONTHLY_THRESHOLDS.get(target, (50.0, 80.0, 100.0))
        if forecast >= p75:
            return "excellent"
        if forecast >= p50:
            return "good"
        if forecast >= p25:
            return "moderate"
        return "poor"

    def classify_solar_day(self, now: datetime | None = None) -> str:
        """Classify today's solar forecast: excellent/good/moderate/poor/very_poor.

        Uses per-month percentile thresholds by default, or custom absolute
        thresholds if configured. CF-8 (LOW): threaded `now` for
        wall-clock-seam anchoring; boot-only callers may omit it and get
        the legacy `dt_util.now()` fallback.
        """
        forecast = self.solcast_today
        if forecast is None:
            return "unknown"

        if self._solar_classification_mode == "custom" and self._custom_solar_thresholds:
            for classification, threshold in sorted(
                self._custom_solar_thresholds.items(),
                key=lambda x: x[1],
                reverse=True,
            ):
                if forecast >= threshold:
                    return classification
            return "very_poor"

        # Automatic (monthly) mode — use per-month P25/P50/P75
        from homeassistant.util import dt as dt_util
        month = (now if now is not None else dt_util.now()).month
        p25, p50, p75 = SOLAR_MONTHLY_THRESHOLDS.get(month, (50.0, 80.0, 100.0))
        if forecast >= p75:
            return "excellent"
        if forecast >= p50:
            return "good"
        if forecast >= p25:
            return "moderate"
        return "poor"

    # ------------------------------------------------------------------
    # Inclement-weather reserve cycle — supersedes has_storm_forecast().
    # AlertClassifier (outage gate → certainty → severity) + ConditionElector
    # + SolarHorizon, fused by InclementFusion into a graduated hold-depth
    # decision (full_hold / partial_hold / allow_discharge). Cached per tick.
    # ------------------------------------------------------------------

    def _inclement_config(self) -> dict[str, Any]:
        """Resolve inclement config from the CM entry options (with defaults).

        Read at runtime (not via constructor) so energy.py needs no edit —
        the battery resolves the same CM options energy.py reads at :3264.
        """
        from .energy_const import (
            CONF_INCLEMENT_NWS_ALERTS_ENTITY,
            CONF_INCLEMENT_GRID_PRECHARGE_ON_HOLD,
            CONF_INCLEMENT_PARTIAL_HOLD_RESERVE_FLOOR,
            CONF_INCLEMENT_RECOVERABLE_SURPLUS_MARGIN_PCT,
            CONF_INCLEMENT_CONDITION_CORROBORATION_MODE,
            CONF_INCLEMENT_WATCH_REQUIRES_CORROBORATION,
            CONF_INCLEMENT_BLIND_FULL_HOLD_FLOOR,
            CONF_INCLEMENT_PREONSET_FLOOR,
            INCLEMENT_PREONSET_FLOOR_PCT,
            DEFAULT_INCLEMENT_GRID_PRECHARGE_ON_HOLD,
            DEFAULT_INCLEMENT_PARTIAL_HOLD_RESERVE_FLOOR,
            DEFAULT_INCLEMENT_RECOVERABLE_SURPLUS_MARGIN_PCT,
            DEFAULT_INCLEMENT_CONDITION_CORROBORATION_MODE,
            DEFAULT_INCLEMENT_WATCH_REQUIRES_CORROBORATION,
        )
        opts: dict[str, Any] = {}
        # Test / programmatic override seam — when set, used verbatim (skips
        # the CM-entry lookup). Production never sets this.
        override = getattr(self, "_inclement_config_override", None)
        if isinstance(override, dict):
            opts = override
        else:
            try:
                from ..const import (
                    DOMAIN as _DOMAIN_KEY,
                    CONF_ENTRY_TYPE,
                    ENTRY_TYPE_COORDINATOR_MANAGER,
                )
                for entry in self.hass.config_entries.async_entries(_DOMAIN_KEY):
                    merged = {**entry.data, **entry.options}
                    if merged.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_COORDINATOR_MANAGER:
                        opts = merged
                        break
            except Exception:  # noqa: BLE001 — test harness / pre-wire safety
                opts = {}

        # Stage E E1.3: the operator alert selection, rebuilt every tick from
        # the four stored override lists (no cache, no module global).
        from .inclement import build_selection

        try:
            selection = build_selection(opts)
        except Exception:  # noqa: BLE001 — never lose the decision; None =
            # zero overrides (the table defaults).
            _LOGGER.debug("inclement: build_selection failed", exc_info=True)
            selection = None

        return {
            "nws_alerts_entity": opts.get(CONF_INCLEMENT_NWS_ALERTS_ENTITY) or "",
            "selection": selection,
            "grid_precharge_on_hold": bool(opts.get(
                CONF_INCLEMENT_GRID_PRECHARGE_ON_HOLD,
                DEFAULT_INCLEMENT_GRID_PRECHARGE_ON_HOLD,
            )),
            # C-4 — guard int() against a hand-edited / migrated non-numeric
            # stored option so a malformed value falls back to the default
            # instead of raising (which would degrade the whole decision to
            # allow_discharge and silently disable holds).
            "partial_hold_reserve_floor": _coerce_int_or_default(
                opts.get(CONF_INCLEMENT_PARTIAL_HOLD_RESERVE_FLOOR),
                DEFAULT_INCLEMENT_PARTIAL_HOLD_RESERVE_FLOOR,
            ),
            "surplus_margin_pct": _coerce_int_or_default(
                opts.get(CONF_INCLEMENT_RECOVERABLE_SURPLUS_MARGIN_PCT),
                DEFAULT_INCLEMENT_RECOVERABLE_SURPLUS_MARGIN_PCT,
            ),
            "corroboration_mode": opts.get(
                CONF_INCLEMENT_CONDITION_CORROBORATION_MODE,
                DEFAULT_INCLEMENT_CONDITION_CORROBORATION_MODE,
            ),
            "watch_requires_corroboration": bool(opts.get(
                CONF_INCLEMENT_WATCH_REQUIRES_CORROBORATION,
                DEFAULT_INCLEMENT_WATCH_REQUIRES_CORROBORATION,
            )),
            # EC storm/blind Stage A D-A5: the blind full-hold floor slider,
            # read from entry.options every tick (no setter, no cache).
            "blind_full_hold_floor": max(0, min(100, _coerce_int_or_default(
                opts.get(CONF_INCLEMENT_BLIND_FULL_HOLD_FLOOR),
                INCLEMENT_BLIND_FULL_HOLD_FLOOR_PCT,
            ))),
            # EC storm Stage B D-B6: the pre-onset floor slider, same
            # options-read path (no setter, no cache).
            "preonset_floor": max(0, min(100, _coerce_int_or_default(
                opts.get(CONF_INCLEMENT_PREONSET_FLOOR),
                INCLEMENT_PREONSET_FLOOR_PCT,
            ))),
        }

    def _read_nws_alerts(self, entity_id: str) -> Any:
        """Read the NWS alerts sensor's ``attributes.Alerts`` list; None-safe."""
        if not entity_id:
            return None
        try:
            state = self.hass.states.get(entity_id)
        except Exception:  # noqa: BLE001
            return None
        if state is None:
            return None
        try:
            return getattr(state, "attributes", {}).get("Alerts")
        except Exception:  # noqa: BLE001
            return None

    def _weather_manager(self) -> Any:
        """Resolve the WeatherProviderManager from hass.data; None when absent."""
        try:
            from ..const import DOMAIN as _DOMAIN_KEY
            return self.hass.data.get(_DOMAIN_KEY, {}).get("weather_manager")
        except Exception:  # noqa: BLE001
            return None

    def _inclement_decision(
        self, tou_period: str, now: datetime,
    ) -> Any:
        """Build (and per-tick cache) the fused InclementDecision."""
        # Per-tick cache: same `now` → reuse (attribute reads don't re-derive).
        if (
            self._last_inclement_decision is not None
            and self._last_inclement_decision_at == now
        ):
            return self._last_inclement_decision

        from .inclement import (
            AlertClassifier,
            InclementFusion,
            _allow_discharge_decision,
            classifier_input,
            update_alert_memory,
        )

        cfg = self._inclement_config()
        soc = self.battery_soc

        # AlertClassifier on the NWS sensor (if configured). EC storm Stage B:
        # D-B3 feed health + hold memory, then classify the union (the
        # D-B1 window split happens inside classify, after the union).
        _nws_eid = cfg["nws_alerts_entity"]
        alerts = self._read_nws_alerts(_nws_eid)
        _selection = cfg.get("selection")
        classifier = AlertClassifier(selection=_selection)
        try:
            _healthy = self._nws_feed_healthy(_nws_eid, now) if _nws_eid else False
            self._inclement_alerts_stale = bool(_nws_eid) and not _healthy
            _cleared = update_alert_memory(
                self._inclement_alert_memory, alerts, _healthy, now,
                selection=_selection,
            )
            for _cid, _cev, _creason in _cleared:
                self._inclement_pending_rows.append((
                    "inclement_memory_cleared",
                    f"inclement_memory_cleared {_cev} ({_creason})",
                    {"id": _cid, "event": _cev, "reason": _creason},
                ))
            classification = classifier.classify(
                classifier_input(alerts, self._inclement_alert_memory, now),
                now=now,
            )
        except Exception:  # noqa: BLE001 — never let detection crash the tick
            _LOGGER.debug("inclement: alert classify failed", exc_info=True)
            self._last_inclement_gated_out = ()
            decision = _allow_discharge_decision(self.reserve_soc, reason="classify_error")
            self._cache_inclement(decision, now)
            return decision
        self._last_inclement_gated_out = classification.gated_out_events
        self._queue_inclement_drift(classification.drift)

        # ConditionElector cross-check via the weather manager (D-L fail-mode:
        # NWS absent → condition-only path).
        condition_stormy = False
        condition_count = 0
        mgr = self._weather_manager()
        if mgr is not None and hasattr(mgr, "current_storm_condition"):
            try:
                cond = mgr.current_storm_condition(cfg["corroboration_mode"])
                condition_stormy = bool(cond.is_stormy)
                condition_count = int(cond.healthy_provider_count)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("inclement: condition election failed", exc_info=True)

        fusion = InclementFusion(
            reserve_soc=self.reserve_soc,
            partial_hold_reserve_floor=cfg["partial_hold_reserve_floor"],
            grid_precharge_on_hold=cfg["grid_precharge_on_hold"],
            watch_requires_corroboration=cfg["watch_requires_corroboration"],
            surplus_margin_pct=cfg["surplus_margin_pct"],
            storm_charge_threshold=DEFAULT_STORM_CHARGE_THRESHOLD,
            blind_full_hold_floor=cfg.get(
                "blind_full_hold_floor", INCLEMENT_BLIND_FULL_HOLD_FLOOR_PCT,
            ),
            preonset_floor=cfg.get("preonset_floor", INCLEMENT_PREONSET_FLOOR_PCT),
            polygon_import_guard_tripped=self._polygon_import_guard_tripped(
                cfg["grid_precharge_on_hold"],
            ),
        )
        self._last_inclement_classification = classification
        confirmed = self._forecast_confirmed_ids(classification, now)
        self._last_forecast_confirmed = confirmed
        decision = fusion.decide(
            battery=self,
            classification=classification,
            condition_stormy=condition_stormy,
            condition_provider_count=condition_count,
            tou_period=tou_period,
            now=now,
            current_soc=soc,
            bottom_rate=self._is_bottom_rate(now, tou_period),
            forecast_confirmed_ids=confirmed,
            preonset_latch=self._preonset_precharge_latch,
            preonset_buy_schedule=self._preonset_buy_schedule,
        )
        self._last_inclement_selection_attr = self._selection_attr(
            classification, _selection, confirmed,
            bool(cfg["grid_precharge_on_hold"]), now,
        )
        self._cache_inclement(decision, now)
        return decision

    @staticmethod
    def _selection_attr(
        classification: Any, selection: Any, confirmed: frozenset[str],
        option_on: bool, now: datetime,
    ) -> dict[str, Any] | None:
        """Stage E E1.7 `inclement_selection` attr (display only): per
        active / prepare alert, what the operator selection made of it."""
        try:
            from .inclement import _resolve_selection, polygon_topup_records
            sel = _resolve_selection(selection)
            recs = list(getattr(classification, "active_alerts", ()) or ())
            seen = {id(r) for r in recs}
            recs += [
                r for r in (getattr(classification, "prepare_alerts", ()) or ())
                if id(r) not in seen
            ]
            in_cap = {
                r.alert_id for r in polygon_topup_records(
                    [r for r in recs if r.polygon_local], now,
                )
            }
            overridden = {
                n.casefold() for _k, names in sel.overrides for n in names
            }
            out = []
            for r in recs:
                cf = r.event.casefold()
                if cf in sel.unlisted:
                    source = "unlisted"
                elif cf in sel.widened:
                    source = "widened"
                elif cf in overridden:
                    source = "override"
                else:
                    source = "table"
                if r.tier not in ("warn", "watch"):
                    level = "notice"
                elif r.precharge_eligible:
                    level = "hold+buy"
                else:
                    level = "hold"
                if not option_on:
                    gate = "option_off"
                elif not r.precharge_eligible:
                    gate = "not_selected"
                elif r.polygon_local:
                    gate = (
                        "polygon_in_cap" if r.alert_id in in_cap
                        else "polygon_out_of_cap"
                    )
                elif r.alert_id is not None and r.alert_id in confirmed:
                    gate = "forecast_confirmed"
                else:
                    gate = "forecast_unconfirmed"
                out.append({
                    "event": r.event,
                    "level": level,
                    "source": source,
                    "corroborable": bool(r.corroborable),
                    "buy_gate": gate,
                })
            return {
                "alerts": out,
                "overrides": {k: list(v) for k, v in sel.overrides},
            }
        except Exception:  # noqa: BLE001 — display never breaks the tick
            _LOGGER.debug("inclement: selection attr failed", exc_info=True)
            return None

    def _grid_buy_stamp(self, decision: Any, preonset: bool = False) -> dict[str, Any]:
        """Per-tick record of an inclement grid-buy emission (observability:
        the ONE NM per buy episode). Episode key = (leg, alert ID).

        A-LOW-1 / D-LOW-4: the named record satisfies the SAME predicate as
        the gate that authorised the buy (zone: eligible non-polygon AND
        forecast-confirmed; polygon: inside its cap window), and the pick is
        order-independent (lowest alert ID), so the dedup key cannot flip
        when the feed reorders."""
        if preonset:
            return {
                "leg": "preonset",
                "alert_id": getattr(decision, "preonset_alert_id", None),
                "event": getattr(decision, "preonset_event", None),
                "target": getattr(decision, "preonset_target", None),
                "forecast_confirmed": bool(
                    getattr(decision, "buy_forecast_confirmed", False)
                ),
            }
        cls = self._last_inclement_classification
        leg = getattr(decision, "precharge_leg", None) or "zone"
        hold = tuple(getattr(cls, "hold_alerts", ()) or ())
        cands: list[Any] = []
        try:
            if leg == "polygon":
                from homeassistant.util import dt as dt_util
                from .inclement import polygon_topup_records
                cands = polygon_topup_records(hold, dt_util.now())
            else:
                confirmed = self._last_forecast_confirmed or frozenset()
                cands = [
                    r for r in hold
                    if not r.polygon_local and r.precharge_eligible
                    and r.alert_id is not None and r.alert_id in confirmed
                ]
        except Exception:  # noqa: BLE001 — observability never breaks emission
            cands = []
        rec = min(cands, key=lambda r: str(r.alert_id)) if cands else None
        # getattr throughout: observability must never break the emission
        # it annotates (decision doubles may carry only the hold fields).
        return {
            "leg": leg,
            "alert_id": rec.alert_id if rec else None,
            "event": (
                rec.event if rec else getattr(decision, "contributing_event", None)
            ),
            "target": DEFAULT_STORM_CHARGE_THRESHOLD,
            "forecast_confirmed": bool(
                getattr(decision, "buy_forecast_confirmed", False)
            ),
        }

    def _cfg_buy_commanded(self, res: dict[str, Any]) -> bool:
        """D-LOW-1: does this `_result` actually command a grid charge? True
        iff it kept ``charge_from_grid`` AND either emits a CFG
        ``switch.turn_on`` or the CFG already reads on. False when a
        chokepoint inside `_result` withheld / suppressed it (cloud-only
        SOC withhold, degraded ON-heal suppression, no write target)."""
        if not res.get("charge_from_grid"):
            return False
        if any(a.get("service") == "switch.turn_on" for a in res.get("actions", ())):
            return True
        try:
            return self._get_state_bool(self._get_entity(
                "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY, role="write",
            )) is True
        except Exception:  # noqa: BLE001
            return False

    def _stamp_grid_buy(self, res: dict[str, Any], decision: Any,
                        preonset: bool = False) -> dict[str, Any]:
        """Stamp the per-tick grid buy only when `_result` commanded it."""
        if self._cfg_buy_commanded(res):
            self._tick_grid_buy = self._grid_buy_stamp(decision, preonset=preonset)
        return res

    def _polygon_import_guard_tripped(self, option_on: bool) -> bool:
        """D-B2a Rev 3.3 M4: REUSE the arbitrage grid-import guard for the
        polygon immediate leg, only when its toggle is on (live OFF: the
        Enphase firmware curtails on breaker size). Evaluated only when the
        precharge option is on (option-off ticks read nothing new)."""
        if not option_on or not self._arbitrage_grid_import_guard_enabled:
            return False
        try:
            return bool(self._grid_import_guard_triggered())
        except Exception:  # noqa: BLE001
            return False

    def _forecast_confirmed_ids(self, classification: Any, now: datetime) -> frozenset[str]:
        """Stage C D-C2 + INV-6(vii): alert IDs whose local forecast confirms
        the product's hazard over ``[max(now, start), end]`` (capped at
        FORECAST_WINDOW_MAX_H). Latched per ID until that alert's end.
        Zone (non-polygon) HOLD records only: active + prepare. Outlook None
        → not confirmed (no corroboration, no buy). Never raises."""
        from datetime import timedelta as _td
        from .energy_const import FORECAST_WINDOW_MAX_H
        from .inclement import _dt_lt, forecast_confirms, forecast_family
        latch = self._forecast_confirm_latch
        for k in list(latch):
            try:
                if _dt_lt(latch[k], now):
                    del latch[k]
            except Exception:  # noqa: BLE001
                del latch[k]
        records = list(getattr(classification, "hold_alerts", ()) or ()) + list(
            getattr(classification, "prepare_alerts", ()) or ()
        )
        evals: list[dict[str, Any]] = []
        confirmed: set[str] = set()
        mgr = None
        for r in records:
            if r.polygon_local or not r.alert_id or forecast_family(r.event) is None:
                continue
            if r.alert_id in latch:
                confirmed.add(r.alert_id)
                continue
            if mgr is None:
                mgr = self._weather_manager() or False
            outlook = None
            start = now if (r.start is None or _dt_lt(r.start, now)) else r.start
            end = r.end
            cap = start + _td(hours=FORECAST_WINDOW_MAX_H)
            if _dt_lt(cap, end):
                end = cap
            if mgr and hasattr(mgr, "hourly_outlook"):
                try:
                    outlook = mgr.hourly_outlook(start, end)
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("inclement: hourly_outlook failed", exc_info=True)
                    outlook = None
            ok = forecast_confirms(r.event, outlook)
            evals.append({"id": r.alert_id, "event": r.event,
                          "outlook": outlook, "confirms": ok})
            if ok:
                latch[r.alert_id] = r.end
                confirmed.add(r.alert_id)
        self._last_forecast_eval = {"evals": evals, "latched_ids": sorted(latch)}
        return frozenset(confirmed)

    def _is_bottom_rate(self, now: datetime, tou_period: str) -> bool:
        """EC storm Stage B D-B4: TOU engine bottom rate (rate rank, not
        name); engine absent → the legacy ``off_peak`` literal (byte-safe)."""
        tou = getattr(self, "_tou", None)
        if tou is None or not hasattr(tou, "is_bottom_rate"):
            return tou_period == "off_peak"
        try:
            return bool(tou.is_bottom_rate(now))
        except Exception:  # noqa: BLE001
            return tou_period == "off_peak"

    def _nws_last_updated_entity(self, alerts_eid: str) -> str | None:
        """D-B3: the nws_alerts ``last_updated`` timestamp sensor that is
        the sibling of the configured alerts entity (same config entry,
        unique_id carries ``last_updated``; nws_alerts/sensor.py:19-24, 58).
        None when unresolvable (one warning per boot)."""
        try:
            from homeassistant.helpers import entity_registry as er
            reg = er.async_get(self.hass)
            ent = reg.async_get(alerts_eid)
            if ent is not None and ent.config_entry_id:
                for sib in er.async_entries_for_config_entry(
                    reg, ent.config_entry_id,
                ):
                    if (
                        sib.entity_id != alerts_eid
                        and sib.entity_id.startswith("sensor.")
                        and "last_updated" in str(sib.unique_id or "")
                    ):
                        return sib.entity_id
        except Exception:  # noqa: BLE001
            pass
        if not self._nws_ts_unresolved_warned:
            self._nws_ts_unresolved_warned = True
            _LOGGER.warning(
                "inclement: NWS last_updated sibling of %s not resolved — "
                "feed staleness uses the unavailable/unknown leg only",
                alerts_eid,
            )
        return None

    def _nws_feed_healthy(self, alerts_eid: str, now: datetime) -> bool:
        """D-B3: healthy = alerts sensor not unavailable/unknown AND the
        ``last_updated`` sibling's ``State.last_changed`` is within
        ``NWS_ALERTS_STALE_S`` of ``now`` (its value changes every
        successful poll; the alerts sensor's own timestamps do not advance
        on a steady alert)."""
        try:
            st = self.hass.states.get(alerts_eid)
        except Exception:  # noqa: BLE001
            st = None
        if st is None or st.state in ("unavailable", "unknown"):
            return False
        ts_eid = self._nws_last_updated_entity(alerts_eid)
        if ts_eid is None:
            return True
        ts = self.hass.states.get(ts_eid)
        if ts is None or ts.state in ("unavailable", "unknown"):
            return False
        changed = getattr(ts, "last_changed", None)
        if changed is None:
            return False
        try:
            age = (now - changed).total_seconds()
        except TypeError:
            return False
        return age <= NWS_ALERTS_STALE_S

    def _queue_inclement_drift(self, drift: Any) -> None:
        """D-B2 trip-wire: one warning + one ``inclement_code_drift`` row per
        (event, code, kind) per boot."""
        for event, code, kind in drift or ():
            key = (str(event).casefold(), code, kind)
            if key in self._inclement_drift_seen:
                continue
            self._inclement_drift_seen.add(key)
            if kind == "mismatch":
                _LOGGER.warning(
                    "inclement: product code/name drift — event=%r code=%r",
                    event, code,
                )
            self._inclement_pending_rows.append((
                "inclement_code_drift",
                f"inclement_code_drift {event} {code} ({kind})",
                {"event": event, "code": code, "kind": kind},
            ))

    def _cache_inclement(self, decision: Any, now: datetime) -> None:
        """Cache the decision and fire the transition signal if (tier, depth) changed."""
        self._last_inclement_decision = decision
        self._last_inclement_decision_at = now
        state = (decision.tier, decision.hold_depth)
        if state != self._last_inclement_signal_state:
            prev = self._last_inclement_signal_state
            self._last_inclement_signal_state = state
            if decision.hold_depth != "allow_discharge" or prev is not None:
                _LOGGER.info(
                    "Inclement state change: tier=%s hold_depth=%s source=%s reason=%s",
                    decision.tier, decision.hold_depth, decision.source, decision.reason,
                )
            try:
                from homeassistant.helpers.dispatcher import async_dispatcher_send
                from ..const import DOMAIN as _DOMAIN_KEY  # noqa: F401
                from .signals import SIGNAL_INCLEMENT_STATE_CHANGED
                async_dispatcher_send(
                    self.hass,
                    SIGNAL_INCLEMENT_STATE_CHANGED,
                    {
                        "tier": decision.tier,
                        "hold_depth": decision.hold_depth,
                        "source": decision.source,
                        "expires_at": decision.expires_at_iso(),
                        "reserve_floor": decision.reserve_floor,
                        "reason": decision.reason,
                    },
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("inclement: signal dispatch failed", exc_info=True)

    def _inclement_attrs(self) -> dict[str, Any]:
        """Observability attributes derived from the cached inclement decision.

        Reads the per-tick cache populated by determine_mode — does NOT
        re-evaluate detection on attribute reads. Returns a back-compat-safe
        attribute pack (storm_forecast preserved) even before the first tick.
        """
        decision = self._last_inclement_decision
        if decision is None:
            return {
                "storm_forecast": False,
                "inclement_hold_depth": "allow_discharge",
                "inclement_tier": "none",
                "inclement_source": "none",
                "active_alert_event": None,
                "inclement_gated_out_events": [],
                "inclement_expires_at": None,
                "inclement_grid_precharge": False,
                "inclement_reserve_floor": self.reserve_soc,
                "inclement_reason": "initializing",
                "inclement_solar_horizon": {},
                "inclement_alerts_stale": self._inclement_alerts_stale,
                **self._stage_b_attrs(None),
            }
        gated_out: list[str] = list(self._last_inclement_gated_out)
        try:
            sh = decision.solar_horizon.as_dict()
        except Exception:  # noqa: BLE001
            # B-LOW-1 — log so a malformed horizon dropping from the attr pack
            # is visible during L5 live validation rather than silent.
            _LOGGER.debug(
                "inclement: solar_horizon.as_dict() failed; "
                "dropping sub-dict from attr pack", exc_info=True,
            )
            sh = {}
        return {
            "storm_forecast": decision.hold_depth != "allow_discharge",
            "inclement_hold_depth": decision.hold_depth,
            "inclement_tier": decision.tier,
            "inclement_source": decision.source,
            "active_alert_event": decision.contributing_event,
            "inclement_gated_out_events": gated_out,
            "inclement_expires_at": decision.expires_at_iso(),
            "inclement_grid_precharge": decision.grid_precharge,
            "inclement_reserve_floor": decision.reserve_floor,
            "inclement_reason": decision.reason,
            "inclement_solar_horizon": sh,
            # EC storm Stage B D-B3: feed health of the last decision.
            "inclement_alerts_stale": self._inclement_alerts_stale,
            **self._stage_b_attrs(decision),
        }

    def _stage_b_attrs(self, decision: Any) -> dict[str, Any]:
        """EC storm Stage B/C display attrs (D-B6 item 7, D-B2a L4, D-B7,
        D-C3). Display only — no decision path reads them."""
        from homeassistant.util import dt as dt_util
        cls = self._last_inclement_classification
        pre = None
        if decision is not None and getattr(decision, "preonset_target", None) is not None:
            _st = decision.preonset_start
            _ff = getattr(decision, "preonset_floor_from", None)
            pre = {
                # Stage E E2.4: `floor` is the VALUE; `active` says whether
                # it is registered this tick; `floor_from` when it starts.
                "floor": decision.preonset_target,
                "active": getattr(decision, "preonset_floor", None) is not None,
                "floor_from": dt_util.as_local(_ff).isoformat() if _ff else None,
                "buy_hours": [
                    dt_util.as_local(h).isoformat()
                    for h in (getattr(decision, "preonset_buy_hours", ()) or ())
                ],
                "event_time": dt_util.as_local(_st).isoformat() if _st else None,
                "event_time_source": "onset",
                "start": dt_util.as_local(_st).isoformat() if _st else None,
                "event": decision.preonset_event,
                "class": decision.preonset_class,
                "precharge": bool(decision.preonset_precharge),
                "latch": self._preonset_precharge_latch.get(
                    decision.preonset_alert_id or "",
                ),
            }
        ev = self._last_forecast_eval or {}
        evals = ev.get("evals") or []
        first_ok = next((e for e in evals if e.get("outlook") is not None), None)
        ol = first_ok.get("outlook") if first_ok else None
        buy = {
            "confirmed": bool(getattr(decision, "buy_forecast_confirmed", False))
            if decision is not None else False,
            "outlook": "ok" if ol is not None else "none",
            "window_end": ol.window_end.isoformat() if ol is not None else None,
        }
        mgr = self._weather_manager()
        fetched_at = None
        providers_ok = 0
        try:
            fetched_at = getattr(mgr, "hourly_fetched_at", None)
            providers_ok = int(getattr(mgr, "hourly_providers_ok", 0) or 0)
        except Exception:  # noqa: BLE001
            pass
        forecast = {
            "fetched_at": fetched_at.isoformat() if fetched_at else None,
            "providers_ok": providers_ok,
            "window_end": ol.window_end.isoformat() if ol is not None else None,
            "min_temp": ol.min_temp_f if ol is not None else None,
            "max_pop": ol.max_pop if ol is not None else None,
            "max_gust": ol.max_gust if ol is not None else None,
            "source": [list(x) for x in ol.sources] if ol is not None else [],
            "confirms": {e["id"]: e["confirms"] for e in evals},
            "latched_ids": list(ev.get("latched_ids") or []),
        }
        return {
            "inclement_preonset": pre,
            "inclement_precharge_eligible": bool(
                getattr(cls, "precharge_eligible", False)
            ),
            "inclement_polygon_topup_active": bool(
                getattr(cls, "polygon_topup_active", False)
            ),
            "inclement_buy_forecast": buy,
            "inclement_forecast": forecast,
            "inclement_selection": getattr(
                self, "_last_inclement_selection_attr", None,
            ),
            "storm_guard_state": self._storm_guard_state,
        }

    # ------------------------------------------------------------------
    # LKG SOC envelope (D5) — thin passthrough over the reusable primitive.
    # ------------------------------------------------------------------
    def soc_envelope(self) -> tuple[float, float] | None:
        """Return (lower_pp, upper_pp) SOC bounds from LKG + physics decay.

        Returns None when either (a) primary SOC is currently available
        (envelope is redundant — consumer should read `battery_soc`
        directly), or (b) no LKG is stored, or (c) LKG age exceeds the
        configured max envelope age.

        Consumers include the blind-window EVSE guard (D1) which uses the
        lower bound to answer "can we prove SOC >= drain threshold right
        now?" — a Yes lets a mid-charge EVSE ride, a No triggers pause.
        """
        from homeassistant.util import dt as dt_util
        from .energy_const import (
            BATTERY_CAPACITY_KWH,
            BATTERY_MAX_CHARGE_KW,
            BATTERY_MAX_DISCHARGE_KW,
            DEFAULT_SOC_LKG_ENVELOPE_MAX_AGE_S,
        )

        # If primary is live, envelope is unnecessary noise.
        # FROZEN-POWER-READ-STALENESS-CLASS-1: use the fresh-read variant
        # (same DEFAULT_BATTERY_SOC_PRIMARY_MAX_AGE_S the resolver at
        # :890 honors) so a FROZEN-VALID primary (state numeric, stamp
        # older than the max age) does NOT falsely suppress envelope
        # engagement. Bug Class #7 (stale data source).
        try:
            from .energy_const import DEFAULT_BATTERY_SOC_PRIMARY_MAX_AGE_S
            primary = self._read_fresh_float(
                self._get_entity("battery_soc"),
                DEFAULT_BATTERY_SOC_PRIMARY_MAX_AGE_S,
                stamp="last_reported",
            )
        except Exception:  # noqa: BLE001
            primary = None
        if primary is not None:
            return None
        if self._soc_lkg is None or self._soc_lkg_at is None:
            return None
        try:
            age = (dt_util.utcnow() - self._soc_lkg_at).total_seconds()
        except Exception:  # noqa: BLE001
            return None
        env = SOCEnvelope(
            capacity_kwh=BATTERY_CAPACITY_KWH,
            max_charge_kw=BATTERY_MAX_CHARGE_KW,
            max_discharge_kw=BATTERY_MAX_DISCHARGE_KW,
        )
        return env.compute(
            self._soc_lkg, age, DEFAULT_SOC_LKG_ENVELOPE_MAX_AGE_S,
        )

    def get_lkg_snapshot(self) -> dict[str, Any] | None:
        """Return LKG {value, at_iso} for D5 persistence; None if unset.

        LKG wave 1 D1: routed through :class:`..lkg.LkgValue.to_blob`.
        On-disk shape preserved verbatim ({"value", "at_iso"}) — the
        generic primitive's optional ``source`` field is dropped here so
        the shipped v5.28.0 blob is byte-identical.
        """
        if self._soc_lkg is None or self._soc_lkg_at is None:
            return None
        try:
            from ..lkg import LkgValue
            lv = LkgValue(
                value=float(self._soc_lkg),
                at=self._soc_lkg_at,
                source=getattr(self, "_soc_source_last", None) or "envoy",
            )
            blob = lv.to_blob()
            return {"value": blob["value"], "at_iso": blob["at_iso"]}
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------------
    # LKG wave 1 D2 — solar production upper envelope
    # ------------------------------------------------------------------
    def solar_production_w_envelope(
        self,
        nameplate_w: float | None = None,
    ) -> "tuple[float, float, str, float] | None":
        """Return ``(lo, hi, tier, stamped)`` for solar production or None.

        LKG wave 1 D2: asymmetric upper envelope over the last known
        live-solar reading. The 4th element ``stamped`` is the raw LKG
        value (last real Envoy reading, not widened) — callers making
        an ADMIT decision MUST gate on this, NOT on ``hi`` (fix-up
        A-HIGH-1: ``hi`` widens toward nameplate purely with age and
        would admit even off a stamped 0 W dusk reading).

        Returns None when:
          * live solar is currently available (envelope is unnecessary
            noise — consumer should read `solar_production_w` directly);
          * no LKG has been stamped yet (fresh boot before any healthy
            read);
          * LKG age exceeds ``DEFAULT_SOLAR_LKG_ENVELOPE_MAX_AGE_S``
            (envelope tier is `expired` — caller falls back to the
            pre-D2 binary-None path).

        ``nameplate_w`` — physical array max in watts, from the
        operator's config-flow field ``CONF_ENERGY_SOLAR_NAMEPLATE_W``
        (rung 2). If the caller passes None we fall back to
        ``DEFAULT_ENERGY_SOLAR_NAMEPLATE_W`` (19400 W). A one-shot
        INFO log surfaces the fallback so the operator can see it —
        this only fires when the field is GENUINELY unset (an older
        config entry with no wired nameplate); a passthrough that
        threads the operator-configured value never triggers it. There
        is NO kill switch: the envelope is always-on when Envoy is
        blind and a recent LKG exists (see nameplate CONF comment).
        """
        from homeassistant.util import dt as dt_util
        from .energy_const import (
            DEFAULT_ENERGY_SOLAR_NAMEPLATE_W,
            DEFAULT_SOLAR_LKG_ENVELOPE_MAX_AGE_S,
            SOLAR_LKG_UPPER_DECAY_S,
            solar_upper_bounds,
        )

        # If live solar is available, the envelope is noise.
        # ENVOY-PRODUCTION-STALE-1 D3-B: use the fresh reader so a frozen
        # solar CT does NOT suppress the LKG envelope (which is precisely
        # what the envelope exists for during Envoy blindness).
        from .energy_const import DEFAULT_SOLAR_PRODUCTION_MAX_AGE_S
        try:
            live = self._read_fresh_power_w(
                "solar_production",
                DEFAULT_SOLAR_PRODUCTION_MAX_AGE_S,
                stamp="last_reported",
            )
        except Exception:  # noqa: BLE001
            live = None
        if live is not None:
            return None
        if self._solar_prod_lkg_w is None or self._solar_prod_lkg_at is None:
            return None

        eff_nameplate = nameplate_w
        if eff_nameplate is None or eff_nameplate <= 0:
            eff_nameplate = float(DEFAULT_ENERGY_SOLAR_NAMEPLATE_W)
            if not getattr(self, "_solar_nameplate_fallback_logged", False):
                _LOGGER.info(
                    "solar envelope: nameplate unwired, falling back to "
                    "DEFAULT_ENERGY_SOLAR_NAMEPLATE_W=%d W (operator can "
                    "set CONF_ENERGY_SOLAR_NAMEPLATE_W in coordinator "
                    "options to override)",
                    DEFAULT_ENERGY_SOLAR_NAMEPLATE_W,
                )
                self._solar_nameplate_fallback_logged = True

        try:
            from ..lkg import LkgValue
            bounds_fn = solar_upper_bounds(
                nameplate_w=eff_nameplate,
                upper_decay_s=SOLAR_LKG_UPPER_DECAY_S,
                max_age_s=DEFAULT_SOLAR_LKG_ENVELOPE_MAX_AGE_S,
            )
            lv = LkgValue(
                value=float(self._solar_prod_lkg_w),
                at=self._solar_prod_lkg_at,
                source=self._solar_prod_source_last or "envoy",
                bounds_fn=bounds_fn,
            )
            lo, hi, tier = lv.envelope(dt_util.utcnow())
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "solar envelope compute failed (swallowed)", exc_info=True,
            )
            return None
        if tier == "expired":
            return None
        # Fix-up A-HIGH-1: expose the stamped LKG value so admit gates
        # evidence on real production, not the age-widened upper bound.
        return (lo, hi, tier, float(self._solar_prod_lkg_w))

    def get_solar_lkg_snapshot(self) -> "dict[str, Any] | None":
        """Return solar LKG {value, at_iso} blob for EC persistence.

        LKG wave 1 D2: mirrors :meth:`get_lkg_snapshot` shape. Persisted
        via `save_energy_state("solar_production_w_lkg", ...)` on the
        EC's existing persist cadence (no new DB writer).
        """
        if self._solar_prod_lkg_w is None or self._solar_prod_lkg_at is None:
            return None
        try:
            from ..lkg import LkgValue
            lv = LkgValue(
                value=float(self._solar_prod_lkg_w),
                at=self._solar_prod_lkg_at,
                source=self._solar_prod_source_last or "envoy",
            )
            blob = lv.to_blob()
            return {"value": blob["value"], "at_iso": blob["at_iso"]}
        except Exception:  # noqa: BLE001
            return None

    def restore_solar_lkg_snapshot(
        self, snap: "dict[str, Any] | None",
    ) -> None:
        """Rehydrate solar LKG from persisted blob (None-safe)."""
        if not snap:
            return
        try:
            from ..lkg import LkgValue
            lv = LkgValue.from_blob(snap)
            if lv is None:
                return
            self._solar_prod_lkg_w = float(lv.value)
            self._solar_prod_lkg_at = lv.at
            self._solar_prod_source_last = lv.source or "envoy"
        except Exception:  # noqa: BLE001
            return

    def restore_lkg_snapshot(self, snap: dict[str, Any] | None) -> None:
        """Rehydrate LKG (value + timestamp) from D5 persistence blob.

        Idempotent + defensive: any parse failure leaves the RAM state
        untouched (a subsequent live SOC read repopulates it anyway).

        LKG wave 1 D1: routed through :meth:`..lkg.LkgValue.from_blob`
        (None-safe, tz-aware promotion preserved).
        """
        if not snap:
            return
        try:
            from ..lkg import LkgValue
            lv = LkgValue.from_blob(snap)
            if lv is None:
                return
            self._soc_lkg = lv.value
            self._soc_lkg_at = lv.at
        except Exception:  # noqa: BLE001
            return

    @property
    def envoy_available(self) -> bool:
        """Whether the Envoy is responding.

        v5.15.x D2: checks the PRIMARY Envoy SOC directly (not the
        three-tier resolver) so a healthy cloud fallback does NOT mask
        a real Envoy outage and prevent the state machine's envoy-
        unavailable branch from firing.

        Fix-up A-HIGH-1 (2026-07-13): despite `current_storage_mode`
        now reading via role="write" (cloud-first under H1), THIS
        consumer must KEEP tracking LOCAL Envoy health. We therefore
        probe the LOCAL storage_mode entity directly here — a cloud
        select that stays reachable while the local Envoy is dead must
        NOT falsely report envoy_available=True. The primary SOC
        (battery_soc) is already a local read (role="read" default) and
        anchors this correctly; the storage_mode probe below is a
        belt-and-braces LOCAL check that never inherits the cloud-first
        redirection.
        """
        # FROZEN-POWER-READ-STALENESS-CLASS-1: envoy_available must not
        # be positive on a frozen-valid SOC (state numeric, stamp older
        # than the max age). Same fresh-read gate as the resolver + the
        # envelope path. Bug Class #7 (stale data source).
        from .energy_const import DEFAULT_BATTERY_SOC_PRIMARY_MAX_AGE_S
        primary_soc = self._read_fresh_float(
            self._get_entity("battery_soc"),
            DEFAULT_BATTERY_SOC_PRIMARY_MAX_AGE_S,
            stamp="last_reported",
        )
        local_storage_mode = self._get_state_str(
            self._get_entity(
                "storage_mode", DEFAULT_STORAGE_MODE_ENTITY, role="read",
            )
        )
        return primary_soc is not None and local_storage_mode is not None

    # ------------------------------------------------------------------
    # v4.5.0 D1: arbitrage four-phase state machine
    # ------------------------------------------------------------------

    def _resolve_target_day(self, now: datetime) -> tuple[str, int]:
        """Return (class, offset_days) for the day of the next high-rate transition.

        DRAIN-TARGET-DAY-STALENESS-1 (D1): factor the class + offset out of
        `_classify_target_day` so drain-path callers (the D1b shared
        helper `_drain_target_for`) can re-pair the multi-day-max
        against the resolver's target day (`classify_solar_day_n(
        offset+1)`), not hardcoded calendar D+2.

        Offset is clamped to >= 0 (offset<=0 means "today"). Falls back
        to `(classify_tomorrow_solar(), 1)` when TOU is unwired or no
        transition is found — byte-identical to the prior
        `_classify_target_day` fallback shape, so all existing callers of
        `_classify_target_day` (which now delegate to
        `_resolve_target_day(now)[0]`) stay unchanged on the fallback
        path. In production configuration `offset ∈ {0, 1}` (INV-DTDS-5).
        """
        # CF-7 source telemetry — record which leg produced the class so
        # the strategy sensor can surface it. See `get_status`
        # `target_day_source` attr. Reset on every call; the last write
        # wins.
        _tou = getattr(self, "_tou", None)
        if _tou is None:
            self._last_target_day_source = "tou_fallback"
            return (self.classify_tomorrow_solar(), 1)
        try:
            nxt = _tou.get_next_high_rate_transition(now)
        except Exception:  # noqa: BLE001 — MED-1 guarded fallback
            # CF-6 (MED-B2): don't silently swallow a TOU raise on the
            # money path — a broken TOU engine at offset==0 previously
            # dropped us onto calendar-tomorrow's class (wrong day).
            # `exc_info=True` so operators can act; keep the guarded
            # fallback so a bad TOU doesn't crash the strategy tick.
            _LOGGER.warning(
                "resolve_target_day: TOU.get_next_high_rate_transition "
                "raised; falling back to calendar-tomorrow class",
                exc_info=True,
            )
            self._last_target_day_source = "tou_raised"
            return (self.classify_tomorrow_solar(), 1)
        if nxt is None:
            self._last_target_day_source = "tou_no_transition"
            return (self.classify_tomorrow_solar(), 1)
        target_dt, _ = nxt
        offset = (target_dt.date() - now.date()).days
        if offset <= 0:
            # CF-7 (MED-B3): at the post-midnight offset==0 flip authority
            # moves to `classify_solar_day()` (Solcast TODAY). If TODAY is
            # briefly `unknown` (transient unavailability, ~00:05
            # rollover), the pre-fix path returned "unknown" -> drain
            # target 40 (DEFAULT_OFFPEAK_DRAIN_UNKNOWN) which stamps as
            # the DP floor and extends EV-hold on days that don't need it.
            # Fall back FIRST to the previously-resolved class (freshness
            # cache), then to calendar-tomorrow's Solcast (usually still
            # populated across the 00:05 boundary), rather than emitting
            # the 40 sentinel. Surface which leg won via
            # `_last_target_day_source`.
            today_cls = self.classify_solar_day()
            if today_cls != "unknown":
                self._last_target_day_source = "solcast_today"
                self._last_resolved_target_class = today_cls
                return (today_cls, 0)
            prev = getattr(self, "_last_resolved_target_class", None)
            if prev is not None and prev != "unknown":
                self._last_target_day_source = "previous_resolved"
                return (prev, 0)
            tmr_cls = self.classify_tomorrow_solar()
            self._last_target_day_source = "tomorrow_solcast_fallback"
            return (tmr_cls, 0)
        if offset == 1:
            self._last_target_day_source = "solcast_tomorrow"
            cls = self.classify_tomorrow_solar()
            self._last_resolved_target_class = cls
            return (cls, 1)
        # offset >= 2 — D3 multi-day path
        self._last_target_day_source = f"solcast_day_{offset + 1}"
        cls = self.classify_solar_day_n(offset)
        self._last_resolved_target_class = cls
        return (cls, offset)

    def _classify_target_day(self, now: datetime) -> str:
        """Class of the day containing the next high-rate transition.

        Delegates to `_resolve_target_day(now)[0]`; kept as a thin alias
        so arbitrage callers (`_recheck_forecast_on_charge_entry`,
        `_evaluate_forecast_gate`, `_get_off_peak_decision`,
        `get_status` render) remain byte-identical.
        """
        return self._resolve_target_day(now)[0]

    def _is_charge_window_open(self, now: datetime) -> bool:
        """True when (next_high_rate_transition - now) <= lead_time_min.

        Returns False when the TOU engine isn't wired or no high-rate
        window is found. v4.5.0 D8's `get_next_high_rate_transition`
        walks across midnight, so this works for cross-day off-peak
        chunks (summer 21:00 → 14:00 next day; winter 21:00 → 05:00).
        """
        if self._tou is None:
            return False
        nxt = self._tou.get_next_high_rate_transition(now)
        if nxt is None:
            return False
        target_dt, _ = nxt
        delta = target_dt - now
        return delta.total_seconds() <= self._arbitrage_charge_lead_time_min * 60

    def _recheck_forecast_on_charge_entry(self, now: datetime) -> bool:
        """Re-evaluate the gate at the moment WAIT→CHARGE would fire.

        For same-day target windows (e.g. summer 14:00 mid_peak from an
        08:00 CHARGE entry), this benefits from intraday solar telemetry
        Solcast has accumulated since sunrise. Returns True iff the
        target_day_class is still poor/very_poor (or D+2 equivalent when
        multi_day_horizon_enabled). Caller marks chunk_completed and
        stays in WAIT when this returns False.

        Idempotent within a chunk: the caller (`_get_arbitrage_phase`)
        only invokes this once per chunk via `_chunk_recheck_done`.
        """
        # R3b: an export-planned summer fill is not a poor-day bet; the
        # class re-check must not abort it (F3).
        if self._export_fill_applies(now, "off_peak"):
            return True
        target_class, target_offset = self._resolve_target_day(now)
        if target_class in ("poor", "very_poor"):
            return True
        if self._multi_day_horizon_enabled:
            # ARBITRAGE-GATE-D2-OFFBYONE-1: derive D+1-of-target from the
            # resolver offset (matches drain fix DRAIN-TARGET-DAY-STALENESS-1
            # at line ~5453). Hardcoded n=2 skipped tomorrow when the target
            # day was TODAY (offset 0, cross-midnight window).
            d2_class = self.classify_solar_day_n(target_offset + 1)
            if d2_class in ("poor", "very_poor"):
                return True
        return False

    def _effective_import_kw(self) -> tuple[float, float, float] | None:
        """Single-snapshot non-battery grid import (house + EV draw), in kW.

        Returns ``(effective_kw, net_kw, battery_charge_kw)`` from ONE read
        of each sensor, or ``None`` when ``net_power_w`` is unavailable.
        This is the single source of truth for both the guard predicate and
        its diagnostic record — computing it once and threading the result
        means the value the guard compared is exactly the value recorded
        (no second-read divergence between decision and diagnostic).

        ``net_power_w`` is already unit-normalized via the v4.5.0 sweep (Bug
        Class #30). The battery's own charge power is subtracted before
        comparison: the guard exists to keep house+EV draw from tripping the
        panel breaker, NOT to constrain battery charge-from-grid itself.
        Without the subtraction, arbitrage CHARGE drives ``net_power`` above
        the cap and self-aborts (observed live: net 18.6 kW with battery
        charging 15.8 kW and non-battery draw flat ~2.8 kW tripped 12 kW).

        Sign convention (see ``battery_power_w`` docstring): positive =
        charging, negative = discharging. We subtract only when charging
        (``max(0.0, battery_power_w)``) so a discharging battery cannot
        *raise* the effective import.

        Fail-safe: ``battery_power_w`` None (sensor briefly unavailable) →
        treat battery charge as 0 (do NOT subtract) → effective collapses to
        total ``net_power_w``. A sensor dropout must never *uncap* the guard.
        """
        net_w = self.net_power_w
        if net_w is None:
            return None
        batt_w = self.battery_power_w
        batt_charge_w = max(0.0, batt_w) if batt_w is not None else 0.0
        effective_w = net_w - batt_charge_w
        return (effective_w / 1000.0, net_w / 1000.0, batt_charge_w / 1000.0)

    def _grid_import_guard_triggered(self) -> bool:
        """True iff non-battery grid import exceeds the configured guard.

        Thin predicate over :meth:`_effective_import_kw`. A None reading
        (envoy unavailable) is not a trip — the envoy-unavailable branch
        upstream handles that case. Threshold default 12 kW (60A breaker
        sized); configurable via ``arbitrage_grid_import_guard_kw``.
        """
        snap = self._effective_import_kw()
        if snap is None:
            return False
        return snap[0] > self._arbitrage_grid_import_guard_kw

    def _classify_attain_rung(
        self,
        now: datetime,
        soc: float | None,
        ev_load_w: float,
    ) -> str:
        """arbitrage_solar_attainability_ladder D1.

        Returns one of "rung_0" | "rung_1" | "rung_2" — the LEAST-COST
        intervention this tick. Pure (read-only against external state)
        except for (a) updating the rung-0/rung-1 latches (with 3/3%
        hysteresis), (b) recording a sample into the trailing K-tick window
        so the rung machinery has data when needed, and (c) snapshotting
        diagnostic projection values onto ``self._arb_last_projection_*``.

        Semantics:
          rung_0 — Do nothing. Today's solar (+ current loads, EVs included)
                   projects SOC ≥ target+ENTRY_HYSTERESIS at the high-rate
                   boundary. Gate STAYS CLOSED; _arbitrage_intent=None.
          rung_1 — Pause the EVs and let solar redirect to the battery. The
                   projection with EVs paused (rate uplifted by the
                   REDIRECTABLE EV draw in %/h — the part of ev_load_w not
                   covered by grid import, which needs a fresh net_power;
                   EV-ARBITRAGE-RUNG1-WAIT-OSCILLATION-1) reaches
                   target+ENTRY_HYSTERESIS. Gate STAYS CLOSED;
                   _arbitrage_intent="redirect". A grid-fed EV earns 0.
          rung_2 — Neither passes. Existing arbitrage CHARGE path fires;
                   _arbitrage_intent="breaker"; EVs are paused for
                   compound-load (panel breaker) protection.

        CRITICAL re-entrancy fix (the v5.3.8 self-referential-rate trap
        sibling): when ``_arb_rung1_latch`` is True the EVs are PAUSED, so
        the observed K-tick net-charge rate is INFLATED (their load is
        gone). A naive rung-0 re-check on the next tick would then read
        "SOC will attain with current loads" (EVs off), flip rung-0 closed,
        resume the EVs, load returns, rung-0 fails again → pause again.
        Bang-bang. The EXIT condition for rung-1 must therefore be
        COUNTERFACTUAL — "if we ADDED THE EV LOAD BACK INTO THE PROJECTION,
        would solar still attain?" — NOT the observed-current-rate which
        reflects the paused state.

        Concretely: while latched at rung-1, we subtract ev_load_pct_per_h
        from the rate when evaluating "should we drop to rung-0 / resume
        the EVs". Only when THAT counterfactual passes target+ENTRY does
        the latch release. Mirrors v5.3.8's entry-vs-exit asymmetry on
        the attain HOLD.

        Cold boot: <2 samples → return "rung_2" (conservative; same shape
        as v5.3.8 attain cold-boot defer).
        """
        # Fix-up A-MEDIUM-1: per-tick result cache. `_classify_attain_rung`
        # carries side-effects (latch flips, sample recording, snapshot of
        # `_arb_last_ev_load_pct_per_h`); `_gate_is_open` is called twice
        # per rung-2 tick (once from `determine_mode` directly, once from
        # `_get_arbitrage_phase`). Cache the rung for the current `now` so
        # the second call is a pure read — the latch + snapshot side-effects
        # land EXACTLY ONCE per tick. Cache key is the `now` timestamp so a
        # fresh tick invalidates automatically. `_arbitrage_intent` is also
        # stamped here so `_gate_is_open`'s second call sees a stable value.
        cache_tick = getattr(self, "_arb_rung_cache_tick", None)
        cache_rung = getattr(self, "_arb_rung_cache_rung", None)
        if cache_tick is not None and cache_tick == now and cache_rung is not None:
            return cache_rung

        # Always feed the trailing-window sampler so the rung machinery
        # has data ready when the forecast gate next opens. The attain
        # branch ALSO samples on its own path and the sampler does NOT
        # dedupe: on rung_0/rung_1 ticks (gate closed → attain branch runs)
        # the same (now, soc) is appended twice, so the K+1 window covers
        # ~2 ticks there, not K. Not idempotent; see
        # EC-ATTAIN-RATE-DUP-SAMPLE-1.
        self._record_attain_sample(now, soc)

        # EC strategy revision b1 (F2 EFF): the rung projections compare
        # against the EFFECTIVE target of the off_peak target window.
        _eff_target = self.effective_peak_buffer_target(now, "off_peak")
        if soc is None or _eff_target is None:
            self._arb_last_rung = "rung_2"
            self._arb_rung_cache_tick = now
            self._arb_rung_cache_rung = "rung_2"
            return "rung_2"
        # When SOC already ≥ target, the rung machinery has nothing to add
        # — the existing HOLD phase (in _get_arbitrage_phase) is the right
        # behavior (lock reserve at peak_buffer_target without commanding
        # grid charge). Returning "rung_2" here lets _gate_is_open open
        # the forecast gate, the HOLD short-circuit fires, and grid is
        # NOT pulled (HOLD's charge_from_grid=False).
        if soc >= _eff_target:
            self._arb_last_rung = "rung_2"
            self._arb_rung_cache_tick = now
            self._arb_rung_cache_rung = "rung_2"
            return "rung_2"

        # Boundary math reused from the v5.3.8 attain machinery (off_peak
        # path). When the boundary cannot be resolved, fail to rung_2.
        _bnd_dt, _bnd_period, mins = self._attain_target_boundary(now, "off_peak")
        if mins is None or mins <= 0:
            self._arb_last_rung = "rung_2"
            self._arb_rung_cache_tick = now
            self._arb_rung_cache_rung = "rung_2"
            return "rung_2"

        rate = self._observed_net_charge_rate_per_hour()
        if rate is None:
            # Cold-boot defer: window <2 samples. Same shape as v5.3.8
            # _should_attain_peak_buffer — conservative, fall to rung_2.
            self._arb_last_rung = "rung_2"
            self._arb_rung_cache_tick = now
            self._arb_rung_cache_rung = "rung_2"
            return "rung_2"

        solar_surplus = self._expected_solar_surplus_pct(now, mins)

        # Convert observed ev_load (W) into a %/h SOC delta using the
        # same divisor the v5.3.8 attain math implicitly uses (battery
        # usable kWh). Capacity unknown → fall back to a conservative
        # constant. The conversion: kW / kWh * 100 = %/h.
        capacity_kwh = self._battery_capacity_kwh()
        if capacity_kwh is None or capacity_kwh <= 0:
            capacity_kwh = ARB_LADDER_DEFAULT_BATTERY_KWH
        ev_load_kw = max(0.0, float(ev_load_w or 0.0)) / 1000.0
        # EV-ARBITRAGE-RUNG1-WAIT-OSCILLATION-1 D1: credit only the EV draw
        # NOT covered by grid import. Pausing a grid-fed EV cuts import and
        # sends nothing to the battery. Requires a fresh net_power (gate
        # only; `net_power_w` itself stays ungated, MED-2); missing/stale →
        # 0 credit → rung-1 entry short-circuits to rung_2.
        redirectable_kw = 0.0
        if ev_load_kw > 0.0 and self._read_fresh_power_w(
            "net_power", DEFAULT_NET_POWER_MAX_AGE_S,
        ) is not None:
            _imp_snap = self._effective_import_kw()
            if _imp_snap is not None:
                redirectable_kw = min(
                    ev_load_kw, max(0.0, ev_load_kw - _imp_snap[0]),
                )
        ev_load_pct_per_h = (redirectable_kw / capacity_kwh) * 100.0

        target = float(_eff_target)
        entry_band = target + ARB_LADDER_ENTRY_HYSTERESIS_PCT
        exit_band = target - ARB_LADDER_EXIT_HYSTERESIS_PCT

        # Rate-extrapolation horizon = DAYLIGHT-GATED (EC-RUNG1-WAIT-EV-
        # PINGPONG-1, PLANNING_ec_daylight_horizon_and_poor_night_floor.md
        # D1). Rung 0/1 are SOLAR-attain predicates by construction — grid
        # charging is a separate windowed action gated inside the arbitrage
        # path. The observed K-tick net-charge `rate` (EV load added back
        # for the rung-1 entry) is extrapolated ONLY while `now` is in
        # daylight (`sunrise <= now < sunset`, the `energy.py` is_daylight
        # predicate shape, bounds from `_daylight_bounds`): a rate observed
        # at night holds no solar information. Before sunrise and after
        # sunset the rate term is 0, so the only solar evidence is the
        # forecast `solar_surplus` term, which `_expected_solar_surplus_pct`
        # already slices to the daylight overlap. v5.17.4 bounded only the
        # END (`sunset - now`) and discarded sunrise, so after midnight the
        # horizon covered the whole night (10-01 rung_1 EV ping-pong).
        # `sunrise_today is None` with a non-None sunset keeps the legacy
        # sunset-only bound (matches the projector's `sunrise_dt=None`
        # default); the except path sets both to None → 0 (unchanged).
        try:
            sunrise_today, sunset_today = self._daylight_bounds(now)
        except Exception:  # noqa: BLE001
            sunrise_today, sunset_today = (None, None)
        in_daylight = (
            sunset_today is not None
            and sunset_today > now
            and (sunrise_today is None or now >= sunrise_today)
        )
        if in_daylight:
            solar_mins_remaining = max(
                0.0, (sunset_today - now).total_seconds() / 60.0,
            )
        else:
            solar_mins_remaining = 0.0
        effective_rate_mins = min(float(mins), solar_mins_remaining)
        rate_hours = effective_rate_mins / 60.0

        # Rate term uses solar-bounded horizon; surplus term is already a
        # daylight-window-sliced %SOC total (see `_expected_solar_surplus_pct`).
        # R7 (unified projector): singleton primitive owns the additive-surplus
        # shape + display clamp. Kill-switch fallback preserves pre-R7
        # arithmetic byte-identical for one release.
        if R7_USE_UNIFIED_PROJECTOR:
            _proj_rung0 = EnergyProjector.project_soc_at_boundary(
                soc=soc,
                rate_pct_per_h=rate,
                mins=mins,
                solar_surplus_pct=solar_surplus,
                source="rung0",
                bound_to_solar_horizon=True,
                now=now,
                sunrise_dt=sunrise_today,
                sunset_dt=sunset_today,
                extra_rate_pct_per_h=0.0,
            )
            raw_projected_rung0 = (
                _proj_rung0.raw_soc_pct
                if _proj_rung0.raw_soc_pct is not None
                else soc + rate * rate_hours + solar_surplus  # R7-SINGLETON-EXEMPT: primitive-None defensive rescue
            )
            projected_rung0 = (
                _proj_rung0.soc_pct
                if _proj_rung0.soc_pct is not None
                else max(0.0, min(100.0, raw_projected_rung0))
            )
        else:
            # R7.2: delete fallbacks
            raw_projected_rung0 = soc + rate * rate_hours + solar_surplus  # R7-SINGLETON-EXEMPT: kill-switch fallback (R7_USE_UNIFIED_PROJECTOR=False)
            # Display clamp: SOC physically cannot exceed 100%.
            projected_rung0 = max(0.0, min(100.0, raw_projected_rung0))
        self._arb_last_projection_rung0 = round(projected_rung0, 1)

        # Night release (EC-RUNG1-WAIT-EV-PINGPONG-1 fix-up, B/D-HIGH-1).
        # Rungs 0/1 are solar-attain predicates; outside daylight (same
        # `in_daylight` predicate as the D1 horizon above) a rung latch taken
        # in daylight must NOT survive — a carried rung_1 latch would keep the
        # EVs paused for "redirect" all night with no solar to redirect.
        # Release ONLY the rung_1 latch (and its remembered EV load); the
        # rung_0 latch and its exit hysteresis (exit below target - exit
        # band) are KEPT at night (operator ruling) so a p0 in
        # [exit, entry) does not flip rung_0 -> rung_2 (grid-charge plan).
        # Rung-1 ENTRY cannot fire at night because with rate_hours == 0
        # (D1) its projection equals projected_rung0.
        if not in_daylight:
            if self._arb_rung1_latch:
                # C-MED-2 hygiene: stale assumed EV-load cleared on release.
                self._arb_last_ev_load_pct_per_h = 0.0
            self._arb_rung1_latch = False

        # CRITICAL ordering: when rung-1 is latched, the COUNTERFACTUAL
        # rung-1 exit logic is the AUTHORITATIVE next-state decision —
        # observed `rate` reflects the EVs being paused and would otherwise
        # spuriously satisfy a naive rung-0 entry. Evaluate rung-1's
        # counterfactual FIRST so the re-entrancy trap is closed.
        if self._arb_rung1_latch:
            # No-solar guard still applies — if surplus collapsed there's
            # nothing to redirect; escalate to rung-2.
            if solar_surplus < ARB_LADDER_SOLAR_NEGLIGIBLE_PCT_PER_H:
                self._arb_rung1_latch = False
                self._arb_last_projection_rung1 = None
                # Fix-up C-MED-2: clear assumed EV-load %/h on rung-1
                # latch release (stale-source #7 hygiene). Subsequent
                # rung-1 entry will re-snapshot from the live load.
                self._arb_last_ev_load_pct_per_h = 0.0
                self._arb_last_rung = "rung_2"
                self._arb_rung_cache_tick = now
                self._arb_rung_cache_rung = "rung_2"
                return "rung_2"
            assumed_ev_pct = getattr(
                self, "_arb_last_ev_load_pct_per_h", 0.0,
            ) or 0.0
            # R7 (unified projector): rung-1 counterfactual — "if EVs came
            # back on" reduces the effective rate by `assumed_ev_pct`.
            if R7_USE_UNIFIED_PROJECTOR:
                _proj_cf = EnergyProjector.project_soc_at_boundary(
                    soc=soc,
                    rate_pct_per_h=rate,
                    mins=mins,
                    solar_surplus_pct=solar_surplus,
                    source="rung1_counterfactual",
                    bound_to_solar_horizon=True,
                    now=now,
                    sunrise_dt=sunrise_today,
                    sunset_dt=sunset_today,
                    extra_rate_pct_per_h=-assumed_ev_pct,
                )
                raw_counterfactual = (
                    _proj_cf.raw_soc_pct
                    if _proj_cf.raw_soc_pct is not None
                    else soc + (rate - assumed_ev_pct) * rate_hours + solar_surplus  # R7-SINGLETON-EXEMPT: primitive-None defensive rescue
                )
                counterfactual_projected = (
                    _proj_cf.soc_pct
                    if _proj_cf.soc_pct is not None
                    else max(0.0, min(100.0, raw_counterfactual))
                )
            else:
                # R7.2: delete fallbacks
                raw_counterfactual = soc + (rate - assumed_ev_pct) * rate_hours + solar_surplus  # R7-SINGLETON-EXEMPT: kill-switch fallback
                counterfactual_projected = max(0.0, min(100.0, raw_counterfactual))
            self._arb_last_projection_rung1 = round(counterfactual_projected, 1)
            if counterfactual_projected >= entry_band:
                # Counterfactual passes (i.e. even with EVs back on, rung-0
                # attains). Release rung-1 latch, latch at rung-0.
                self._arb_rung1_latch = False
                self._arb_rung0_latch = True
                # Fix-up C-MED-2: clear stale assumed EV-load %/h.
                self._arb_last_ev_load_pct_per_h = 0.0
                self._arb_last_rung = "rung_0"
                self._arb_rung_cache_tick = now
                self._arb_rung_cache_rung = "rung_0"
                return "rung_0"
            # Counterfactual still missing entry. Check escalation: the
            # projection with EVs paused (== projected_rung0) must STILL
            # clear exit-band to keep the latch. `rate` only reflects the
            # pause once the window is all post-pause: until its oldest
            # sample is at/after the entry tick the escalation is HELD
            # (EV-ARBITRAGE-RUNG1-WAIT-OSCILLATION-1 D2; ~1 tick on the
            # double-sampled determine_mode path). Night release, solar
            # collapse and the counterfactual exit above stay ungated.
            _hist = self._attain_soc_history
            _latched_at = self._arb_rung1_latched_at
            window_flushed = _latched_at is None or (
                bool(_hist) and _hist[0][0] >= _latched_at
            )
            if window_flushed and projected_rung0 < exit_band:
                self._arb_rung1_latch = False
                # Fix-up C-MED-2: clear stale assumed EV-load %/h.
                self._arb_last_ev_load_pct_per_h = 0.0
                self._arb_last_rung = "rung_2"
                self._arb_rung_cache_tick = now
                self._arb_rung_cache_rung = "rung_2"
                return "rung_2"
            self._arb_last_rung = "rung_1"
            self._arb_rung_cache_tick = now
            self._arb_rung_cache_rung = "rung_1"
            return "rung_1"

        # ── Rung-0 evaluation (no rung-1 latch active) ──────────────────
        if self._arb_rung0_latch:
            if projected_rung0 < exit_band:
                self._arb_rung0_latch = False
            else:
                self._arb_last_rung = "rung_0"
                self._arb_rung_cache_tick = now
                self._arb_rung_cache_rung = "rung_0"
                return "rung_0"
        else:
            if projected_rung0 >= entry_band:
                self._arb_rung0_latch = True
                self._arb_last_rung = "rung_0"
                self._arb_rung_cache_tick = now
                self._arb_rung_cache_rung = "rung_0"
                return "rung_0"

        # ── Rung-1 entry evaluation ─────────────────────────────────────
        # No-solar guard: pausing the EVs frees no usable solar at night /
        # deep overcast. Caller short-circuits to rung-2.
        if solar_surplus < ARB_LADDER_SOLAR_NEGLIGIBLE_PCT_PER_H:
            self._arb_last_projection_rung1 = None
            self._arb_last_rung = "rung_2"
            self._arb_rung_cache_tick = now
            self._arb_rung_cache_rung = "rung_2"
            return "rung_2"

        # D3 observability: the redirect credit evaluated for entry.
        self._arb_last_redirectable_kw = round(redirectable_kw, 2)

        # Not yet latched. ENTRY form: ask "if we paused the EVs (added
        # ev_load_pct_per_h to the rate), would solar attain?"
        if ev_load_pct_per_h <= 0.0:
            # No EV load to redirect — rung-1 collapses into rung-0.
            # Since rung-0 already failed above, fall to rung-2.
            self._arb_last_projection_rung1 = None
            self._arb_last_rung = "rung_2"
            self._arb_rung_cache_tick = now
            self._arb_rung_cache_rung = "rung_2"
            return "rung_2"

        # R7 (unified projector): rung-1 ENTRY — "if we paused EVs" adds
        # `ev_load_pct_per_h` back into the effective rate.
        if R7_USE_UNIFIED_PROJECTOR:
            _proj_r1e = EnergyProjector.project_soc_at_boundary(
                soc=soc,
                rate_pct_per_h=rate,
                mins=mins,
                solar_surplus_pct=solar_surplus,
                source="rung1_entry",
                bound_to_solar_horizon=True,
                now=now,
                sunrise_dt=sunrise_today,
                sunset_dt=sunset_today,
                extra_rate_pct_per_h=ev_load_pct_per_h,
            )
            raw_rung1_entry = (
                _proj_r1e.raw_soc_pct
                if _proj_r1e.raw_soc_pct is not None
                else soc + (rate + ev_load_pct_per_h) * rate_hours + solar_surplus  # R7-SINGLETON-EXEMPT: primitive-None defensive rescue
            )
            projected_rung1_entry = (
                _proj_r1e.soc_pct
                if _proj_r1e.soc_pct is not None
                else max(0.0, min(100.0, raw_rung1_entry))
            )
        else:
            # R7.2: delete fallbacks
            raw_rung1_entry = soc + (rate + ev_load_pct_per_h) * rate_hours + solar_surplus  # R7-SINGLETON-EXEMPT: kill-switch fallback
            projected_rung1_entry = max(0.0, min(100.0, raw_rung1_entry))
        self._arb_last_projection_rung1 = round(projected_rung1_entry, 1)
        if projected_rung1_entry >= entry_band:
            self._arb_rung1_latch = True
            self._arb_rung1_latched_at = now
            # Capture the EV-load %/h at the moment of entry so the
            # counterfactual exit math has a stable assumed load to add
            # back, even after the EVs go to 0 W (paused).
            self._arb_last_ev_load_pct_per_h = ev_load_pct_per_h
            self._arb_last_rung = "rung_1"
            self._arb_rung_cache_tick = now
            self._arb_rung_cache_rung = "rung_1"
            return "rung_1"

        self._arb_last_rung = "rung_2"
        self._arb_rung_cache_tick = now
        self._arb_rung_cache_rung = "rung_2"
        return "rung_2"

    def _forecast_gate_open(self, now: datetime, target_day_class: str) -> bool:
        """The arbitrage gate's FORECAST leg (pure; no latch side effects).

        Extracted verbatim from `_gate_is_open` (EC strategy revision b1)
        so R1's "grid refill scheduled" predicate reads the SAME forecast
        gate the CHARGE path opens on — one predicate, not a copy.
        """
        if target_day_class in ("poor", "very_poor"):
            return True
        if self._multi_day_horizon_enabled:
            # ARBITRAGE-GATE-D2-OFFBYONE-1: pair the target day (which caller
            # resolved via _classify_target_day → _resolve_target_day) with
            # its next-day neighbor, not a fixed n=2. Mirrors DRAIN-TARGET-
            # DAY-STALENESS-1 (line ~5453). In the pre-midnight path
            # target_offset==1, so target_offset+1==2 — byte-identical.
            _, target_offset = self._resolve_target_day(now)
            d2_class = self.classify_solar_day_n(target_offset + 1)
            if d2_class in ("poor", "very_poor"):
                return True
        return False

    def _gate_is_open(
        self,
        now: datetime,
        target_day_class: str,
        ev_load_w: float | None = None,
    ) -> bool:
        """Pre-conditions for *any* arbitrage phase consideration.

        Mirrors the cheat-sheet in the plan: arbitrage_enabled AND
        target_day_class poor/very_poor (or D+2 equivalent) AND grid
        connected. TOU period and storm short-circuit are checked
        upstream in determine_mode() (state matrix invariants 1, 6).

        arbitrage_solar_attainability_ladder D1: when the forecast gate
        would open, consult ``_classify_attain_rung`` to narrow on rung-0
        (do nothing) and rung-1 (suppress arbitrage but pause EVs to
        redirect their solar). Sets ``_arbitrage_intent`` for the caller
        (EnergyCoordinator) to thread into determine_arbitrage_actions.
        """
        if not self._arbitrage_enabled:
            self._arbitrage_intent = None
            self._arb_last_gate_outcome = "disabled"
            return False
        forecast_gate_open = self._forecast_gate_open(now, target_day_class)
        # R3b (REV 2 F3 / R1-H2): with export planned the gate opens on every
        # summer day; the rung classifier (against the export target) still
        # closes it on days solar alone fills.
        if not forecast_gate_open and self._export_fill_applies(now, "off_peak"):
            forecast_gate_open = True
        if not forecast_gate_open:
            # Forecast gate closed entirely → reset latches + clear intent.
            # The v5.3.8 attain branch on the post-gate fallback path is
            # the realized-divergence safety net.
            self._arb_rung0_latch = False
            self._arb_rung1_latch = False
            self._arbitrage_intent = None
            self._arb_last_gate_outcome = "closed_forecast"
            return False

        # Forecast gate open. Narrow via rung classifier.
        soc = self.battery_soc
        if ev_load_w is None:
            ev_load_w = getattr(self, "_tick_ev_load_w", None)
        load_w = 0.0 if ev_load_w is None else float(ev_load_w)
        rung = self._classify_attain_rung(now, soc, load_w)
        if rung == "rung_0":
            self._arbitrage_intent = None
            self._arb_last_gate_outcome = "closed_rung_0"
            return False
        if rung == "rung_1":
            self._arbitrage_intent = "redirect"
            self._arb_last_gate_outcome = "closed_rung_1"
            return False
        # rung_2 — gate opens; existing arbitrage CHARGE path fires.
        self._arbitrage_intent = "breaker"
        self._arb_last_gate_outcome = "open"
        return True

    def _get_arbitrage_phase(
        self,
        soc: float | None,
        now: datetime,
        target_day_class: str,
    ) -> str:
        """Resolve the arbitrage phase for the current decision tick.

        Returns one of WAIT/CHARGE/HOLD/"n/a" (DISCHARGE is handled by
        the existing peak/mid_peak branches in determine_mode). Only
        called from the off_peak branch — caller must ensure that.

        Phase resolution (first-match wins):
            1. SOC ≥ peak_buffer_target → HOLD
            2. chunk_completed             → WAIT (no further action this chunk)
            3. charge_window_open AND
               forecast re-check passes    → CHARGE
            4. charge_window_open AND
               forecast re-check fails     → WAIT (sets chunk_completed)
            5. else                         → WAIT (window not yet open)
        """
        if not self._gate_is_open(now, target_day_class):
            return ARBITRAGE_PHASE_NA

        # Phase 1 — SOC already at/above target. HOLD locks the buffer
        # in place for the upcoming high-rate window. Also reached when
        # solar pushed SOC above target during HOLD itself, or starting
        # SOC was already there.
        _eff_target = self.effective_peak_buffer_target(now, "off_peak")
        if (
            soc is not None and _eff_target is not None
            and soc >= _eff_target
        ):
            return ARBITRAGE_PHASE_HOLD

        # Phase 2 — chunk locked (already completed CHARGE or aborted
        # via re-check). Stay in WAIT for the rest of the chunk; reset
        # only on TOU transition INTO off-peak.
        if self._arbitrage_chunk_completed:
            return ARBITRAGE_PHASE_WAIT

        # Phase 3/4 — charge window open. Recheck once per chunk; abort
        # cleanly if forecast improved (sets chunk_completed).
        if self._is_charge_window_open(now):
            if not self._chunk_recheck_done:
                self._chunk_recheck_done = True
                if not self._recheck_forecast_on_charge_entry(now):
                    self._arbitrage_chunk_completed = True
                    _LOGGER.info(
                        "Arbitrage CHARGE re-check aborted: target_day_class "
                        "improved at %s; chunk locked",
                        now.isoformat(timespec="minutes") if hasattr(now, "isoformat") else now,
                    )
                    return ARBITRAGE_PHASE_WAIT
            # ── v5.17.5 fix-up 4 D-HIGH-1: HOIST degraded-telemetry
            # entry guards ABOVE the entire grid-import guard block.
            # Framing-D leak L1: the grid-import guard's trip-1/2 grace
            # path (below at :return ARBITRAGE_PHASE_CHARGE) fires
            # BEFORE the B-CRIT-1/B-CRIT-2 checks that used to live at
            # the tail of this branch (below the "reset streak" line).
            # Repro: degraded + net 13 kW above 12 kW cap + CFG off →
            # trip=1 → grace ticks → CHARGE returned → fresh turn_on
            # emitted without _degraded_entry_refused ever running.
            # Hoisting closes the leak: fresh CHARGE entry under degraded
            # telemetry is refused BEFORE the grid-import guard has any
            # chance to short-circuit to CHARGE. Already-flowing charges
            # (write-leg CFG live-reads True) may continue — releasing
            # mid-charge is symmetric harm, matching the base-commit
            # semantics.
            if (
                self._degraded_entry_refused("arbitrage_charge_entry")
                or self._breaker_guard_fail_closed_on_blind(
                    "arbitrage_charge_entry",
                )
            ):
                try:
                    _cfg_live = self._get_state_bool(
                        self._get_entity(
                            "charge_from_grid",
                            DEFAULT_CHARGE_FROM_GRID_ENTITY,
                            role="write",
                        )
                    )
                except Exception:  # noqa: BLE001
                    _cfg_live = None
                if _cfg_live is not True:
                    return ARBITRAGE_PHASE_WAIT
            # Defensive guard: if non-battery grid import (house + EV draw)
            # exceeds the configured cap, abort the chunk. Protects against
            # undersized breakers tripping under hardware peak draw the
            # strategy can't directly throttle (Enphase charge_from_grid is
            # binary). v4.5.1 will replace this with proper rate control.
            #
            # ONE snapshot drives both the comparison and the diagnostic, so
            # the recorded kW is exactly what the guard compared. The chunk
            # locks only after the cap is exceeded on N consecutive ticks:
            # at CHARGE entry battery_power_w lags net_power_w by one Envoy
            # poll, so a single tick can read full inrush on net while the
            # battery still reads ~0 — a one-shot lock would lose the whole
            # chunk to sensor lag. A real house+EV overdraw still locks (one
            # extra ~30s tick is within the physical breaker margin).
            snap = self._effective_import_kw()
            if snap is not None and snap[0] > self._arbitrage_grid_import_guard_kw:
                effective_kw, net_kw, batt_charge_kw = snap
                self._arbitrage_guard_consecutive_trips += 1
                if (
                    self._arbitrage_guard_consecutive_trips
                    < ARBITRAGE_GUARD_CONSECUTIVE_TRIPS_TO_LOCK
                ):
                    _LOGGER.info(
                        "Arbitrage grid-import guard trip %d/%d "
                        "(effective=%.1f kW > %.1f kW cap; net=%.1f, "
                        "battery_charge=%.1f) — deferring chunk lock one tick "
                        "to absorb battery-CT lag at charge entry",
                        self._arbitrage_guard_consecutive_trips,
                        ARBITRAGE_GUARD_CONSECUTIVE_TRIPS_TO_LOCK,
                        effective_kw,
                        self._arbitrage_grid_import_guard_kw,
                        net_kw,
                        batt_charge_kw,
                    )
                    return ARBITRAGE_PHASE_CHARGE
                self._arbitrage_chunk_completed = True
                from homeassistant.util import dt as dt_util
                self._arbitrage_guard_aborted_at = dt_util.now().isoformat()
                self._arbitrage_guard_aborted_kw = effective_kw
                _LOGGER.warning(
                    "Arbitrage CHARGE aborted by grid-import guard: "
                    "effective_import=%.1f kW (net=%.1f kW, battery_charge=%.1f kW) "
                    "exceeds threshold=%.1f kW on %d consecutive ticks. Chunk "
                    "locked; will retry next off-peak chunk. (Likely panel "
                    "breaker risk from house+EV draw — consider rate control.)",
                    effective_kw,
                    net_kw,
                    batt_charge_kw,
                    self._arbitrage_grid_import_guard_kw,
                    self._arbitrage_guard_consecutive_trips,
                )
                return ARBITRAGE_PHASE_WAIT
            # Under the cap (or net unavailable) → reset the streak so an
            # earlier transient trip can't carry over into a later window.
            # v5.17.5 fix-up 4 D-HIGH-1: the previous B-CRIT-1/B-CRIT-2
            # guards that lived HERE have been HOISTED above the entire
            # grid-import guard block (see comment before `snap =
            # self._effective_import_kw()` above). No degraded/breaker
            # check needed here — any degraded fresh-entry attempt was
            # already refused before we reached this code.
            self._arbitrage_guard_consecutive_trips = 0
            return ARBITRAGE_PHASE_CHARGE

        # Phase 5 — window not open yet. Battery serves loads naturally.
        return ARBITRAGE_PHASE_WAIT

    @staticmethod
    def _floor_reserve(
        existing: int,
        effective_reserve: int | None,
        hold_depth: str,
    ) -> int:
        """Clamp a reserve_level up to the inclement partial_hold floor.

        Bug Class #53 guard. Byte-identical to ``existing`` unless an active
        ``partial_hold`` supplies a non-None ``effective_reserve`` that
        exceeds ``existing``. ``max()`` can only RAISE — never lower a charge
        target — so a CHARGE toward a higher target is never suppressed.
        Defaults (``None`` / ``"allow_discharge"``) preserve legacy behavior.
        """
        if hold_depth == "partial_hold" and effective_reserve is not None:
            return max(existing, effective_reserve)
        return existing

    def _arbitrage_wait_floor(self, soc: float | None, now: datetime) -> int:
        """Pre-inclement reserve the arbitrage WAIT phase parks at.

        EC daylight-horizon / poor-night plan D2 (operator ruling (a),
        2026-10-03). Shared by the WAIT emitter (`_get_arbitrage_decision`)
        and the `_next_action_estimate` display so the two cannot drift.

        - SOC above the drain floor (or SOC unknown) → the drain floor
          `_drain_target_for(now)` (effective ladder clamp + multi-day max;
          always >= reserve_soc).
        - SOC at/below the floor → park where it is, never below
          reserve_soc: ``max(reserve_soc, int(soc))`` (INV-W0 raise-only vs
          the legacy WAIT ``reserve_soc``).
        No try/except: decision paths observe the raise.

        EC strategy revision b1 R1: while this tick's pre-peak preserve
        floor is set (`_tick_r1_floor`, a grid refill is scheduled before
        the window) the floor is raised to it — energy a refill would
        replace is not drained.
        """
        drain_floor = self._drain_target_for(now)
        r1_floor = self._tick_r1_floor
        if r1_floor is not None and int(r1_floor) > int(drain_floor):
            # Latched value held verbatim at/below it too (no per-tick
            # follow-SOC ratchet → one reserve write per night, F8).
            return int(r1_floor)
        if soc is None or soc > drain_floor:
            return int(drain_floor)
        return max(int(self.reserve_soc), int(soc))

    def _get_arbitrage_decision(
        self,
        soc: float | None,
        now: datetime,
        target_day_class: str,
        tomorrow_class: str,
        current_mode: str | None,
        season: str,
        effective_reserve: int | None = None,
        hold_depth: str = "allow_discharge",
    ) -> dict[str, Any]:
        """Wrap phase resolution + side-effects into the standard decision dict.

        Phase-to-action mapping (per plan's D1):
            WAIT:   reserve = drain floor (`_drain_target_for`) while SOC is
                    above it, else max(reserve_soc, int(soc)); NEVER grid
                    charge (park-only, operator ruling 2026-10-03)
            CHARGE: reserve = peak_buffer_target; grid charge ON
            HOLD:   reserve = peak_buffer_target; no grid charge

        Updates `self._arbitrage_phase` for sensor exposure (D6) and
        sets `self._arbitrage_chunk_completed = True` when CHARGE first
        reaches target (so the next tick goes to HOLD without re-firing).
        """
        phase = self._get_arbitrage_phase(soc, now, target_day_class)
        self._arbitrage_phase = phase
        # EC strategy revision b1 (F2 EFF): CHARGE/HOLD pin the EFFECTIVE
        # target of the off_peak target window.
        _eff_target = self.effective_peak_buffer_target(now, "off_peak")

        if phase == ARBITRAGE_PHASE_HOLD:
            # If we just transitioned WAIT/CHARGE→HOLD via SOC reaching
            # target, mark the chunk completed so a momentary SOC dip
            # doesn't drop us back into CHARGE on the next tick. (Resets
            # only on TOU transition INTO off-peak.)
            self._arbitrage_chunk_completed = True
            self._arbitrage_active = True
            floored = self._floor_reserve(
                _eff_target, effective_reserve, hold_depth,
            )
            suffix = (
                " (partial_hold floor)"
                if floored != _eff_target else ""
            )
            return self._result(
                BATTERY_MODE_SELF_CONSUMPTION,
                f"Arbitrage HOLD — buffer locked at {_eff_target}% "
                f"(target_day={target_day_class}){suffix}",
                current_mode,
                charge_from_grid=False,
                reserve_level=floored,
                season=season,
                tomorrow_solar_class=tomorrow_class,
                arbitrage_active=True,
                arbitrage_phase=phase,
                target_day_class=target_day_class,
            )

        if phase == ARBITRAGE_PHASE_CHARGE:
            self._arbitrage_active = True
            floored = self._floor_reserve(
                _eff_target, effective_reserve, hold_depth,
            )
            suffix = (
                " (partial_hold floor)"
                if floored != _eff_target else ""
            )
            return self._result(
                BATTERY_MODE_SELF_CONSUMPTION,
                f"Arbitrage CHARGE — pulling grid to {_eff_target}% "
                f"(target_day={target_day_class}){suffix}",
                current_mode,
                charge_from_grid=True,
                reserve_level=floored,
                season=season,
                tomorrow_solar_class=tomorrow_class,
                arbitrage_active=True,
                arbitrage_phase=phase,
                target_day_class=target_day_class,
            )

        # WAIT — hold the forecast drain floor (operator ruling 2026-10-03,
        # PLANNING_ec_daylight_horizon_and_poor_night_floor.md D2). This
        # DELIBERATELY REVERSES v4.5.0 "Mistake #7" (no artificial drain
        # target in WAIT — PLANNING_v4.5.0_TRANSITION_NOTES.md:105-111,
        # PLANNING_v4.5.0_battery_strategy_redesign.md:90,:135): on poor /
        # very_poor target days the battery parks at the poor drain floor
        # overnight so solar fills faster, or attain catches up faster.
        # PARK-ONLY: WAIT sets reserve_soc and never commands grid charge
        # (charge_from_grid stays False below); any grid refill toward the
        # floor belongs to the attain path (operator ruling 2026-10-03).
        # Value = the SAME `_drain_target_for(now)` the fallback emitter and
        # the status accessors read (effective ladder clamp + multi-day
        # max) — no second lookup (Bug Class #53). No try/except: decisions
        # observe the raise (`_resolve_target_day(now)` already ran
        # unguarded upstream via `_classify_target_day`).
        # Raise-only vs the legacy WAIT (INV-W0): at/below the floor the
        # battery parks at max(reserve_soc, int(soc)) — never below
        # reserve_soc, so drain sliders == reserve_soc restore legacy WAIT
        # exactly (the kill switch). SOC unknown → the protective floor.
        self._arbitrage_active = False
        wait_base = self._arbitrage_wait_floor(soc, now)
        floored = self._floor_reserve(
            wait_base, effective_reserve, hold_depth,
        )
        suffix = (
            " (partial_hold floor)" if floored != wait_base else ""
        )
        return self._result(
            BATTERY_MODE_SELF_CONSUMPTION,
            f"Arbitrage WAIT — holding drain floor {wait_base}% "
            f"(target_day={target_day_class}, "
            f"lead_time={self._arbitrage_charge_lead_time_min}m){suffix}",
            current_mode,
            charge_from_grid=False,
            reserve_level=floored,
            season=season,
            tomorrow_solar_class=tomorrow_class,
            arbitrage_active=False,
            arbitrage_phase=phase,
            target_day_class=target_day_class,
        )

    # ── v5.17.5 B-CRIT-1: degraded-telemetry entry refusal ─────────────
    # Continuing an already-latched charge on fallback SOC is defensible
    # (the physical import is already flowing; releasing mid-charge causes
    # the same problem in the opposite direction). Starting a FRESH grid
    # import on degraded telemetry is not — the entry predicate ran
    # without an authoritative live-net_power_w reading and the breaker
    # guard cannot fail closed. Callers gate the INACTIVE→charging
    # transition (attain) and the fresh CHARGE emission (off_peak
    # arbitrage) on this predicate.
    def _degraded_entry_refused(self, context: str) -> bool:
        """True iff a FRESH charge-from-grid entry must be refused because
        Envoy telemetry is degraded. Never raises. Logs once per context
        transition into refused so operators see the block.
        """
        if getattr(self, "_degraded_telemetry_source", None) is None:
            return False
        # Log-once-per-context via a small guard set.
        try:
            logged = self.__dict__.setdefault(
                "_degraded_entry_refused_logged", set()
            )
            key = f"{context}:{self._degraded_telemetry_source}"
            if key not in logged:
                _LOGGER.info(
                    "Degraded-telemetry entry REFUSED (%s): SOC source=%s "
                    "— fresh grid-charge entry blocked; already-latched "
                    "charges may continue",
                    context, self._degraded_telemetry_source,
                )
                logged.add(key)
        except Exception:  # noqa: BLE001
            pass
        return True

    # ── v5.17.5 B-CRIT-2: breaker fail-closed on blind telemetry ───────
    # `_effective_import_kw` returns None when `net_power_w is None`.
    # Under the old envoy-blind branch (pre-v5.17.5) this was safe
    # because the upstream guard held every decision. Under the relaxed
    # gate on fallback SOC, a None snap at an entry site means "we cannot
    # measure the panel draw" — for a FRESH charge entry with a ~20 kW
    # target pull this MUST fail closed. Mirrors the LKG blip-latch at
    # energy.py:3958 (`_last_known_grid_charge_on`): treat "cannot read"
    # as "assume trip" when charge intent is fresh.
    def _breaker_guard_fail_closed_on_blind(self, context: str) -> bool:
        """True iff a fresh charge entry must abort because the breaker
        guard cannot read live net power. Only relevant on degraded
        telemetry (blind envoy + fallback SOC).
        """
        if getattr(self, "_degraded_telemetry_source", None) is None:
            return False
        snap = self._effective_import_kw()
        if snap is not None:
            return False
        try:
            logged = self.__dict__.setdefault(
                "_breaker_blind_logged", set()
            )
            if context not in logged:
                _LOGGER.warning(
                    "Breaker guard FAIL-CLOSED (%s): net_power_w "
                    "unreadable while telemetry-blind — refusing fresh "
                    "grid-charge entry (would pull ~20 kW with no live "
                    "panel reading)",
                    context,
                )
                logged.add(context)
        except Exception:  # noqa: BLE001
            pass
        return True

    # ── v5.17.6 D-HIGH-2 EXEMPT-BOUNDED (operator-ratified) ────────────
    # Framing-D leak L2: an inclement full_hold + grid_precharge + soc <
    # threshold branch (energy_battery.py:3767+) STARTS a fresh grid
    # import under degraded telemetry. Operator-ratified semantics
    # (2026-07-15): a storm precharge IS allowed while degraded,
    # bounded by (a) the full_hold decision being fresh (≤30 min — the
    # A2 window; note this gates the DECISION OBJECT which re-derives
    # every 5-min cycle, so it never blocks a living storm hold, only
    # a cached corpse) and (b) at least fallback SOC resolvable
    # (never fully blind — battery_soc is not None).
    #
    # Refuse the precharge START only when:
    #   degraded  AND  (full_hold decision stale >30min OR soc is None)
    # Allowed-degraded path: append the safety-over-cost reason suffix
    # in the caller. Existing precharge (CFG already ON) untouched.
    # Post-restart nuance: an unstamped restored full_hold refuses for
    # the first tick until evaluate_inclement re-affirms (~5 min); the
    # refusal reason must say "awaiting fresh storm evaluation".
    #
    # I-BH2 (v5.17.5 blind-hold total contract) is now EXEMPTED for the
    # bounded storm-precharge case above: fresh grid-charge entries
    # remain refused while degraded EXCEPT the inclement full_hold
    # precharge with a fresh decision + resolvable SOC. See review
    # record v5.17.5 (D-HIGH-2 pending → ratified) for context.
    def _precharge_refused_on_blind(
        self, decision: Any, soc: float | None
    ) -> tuple[bool, str | None]:
        """Return (refused, awaiting_reason).

        Refused iff degraded telemetry AND (full_hold decision is stale
        >30 min OR SOC is fully blind). When decision has never been
        stamped (post-restart restored full_hold), refuse with an
        "awaiting fresh storm evaluation" reason until evaluate_inclement
        re-affirms. When allowed under bounded-degraded exemption,
        returns (False, None) and the caller appends the safety-over-cost
        suffix on the ALLOWED path.
        """
        # Not degraded → no refusal, no reason.
        if getattr(self, "_degraded_telemetry_source", None) is None:
            return (False, None)
        # Fully blind: SOC unresolvable → always refuse. Reason plain.
        if soc is None:
            try:
                logged = self.__dict__.setdefault(
                    "_precharge_blind_logged", set()
                )
                if "soc_none" not in logged:
                    _LOGGER.warning(
                        "Storm precharge REFUSED: SOC unresolvable "
                        "(fully blind) — safety-over-cost cannot be "
                        "sized without any SOC signal",
                    )
                    logged.add("soc_none")
            except Exception:  # noqa: BLE001
                pass
            return (True, None)
        # Freshness of the full_hold decision — parallels the A2
        # de-escalation exemption gate (~line 3614).
        _inc_at = getattr(self, "_last_inclement_decision_at", None)
        if _inc_at is None:
            # Restored-from-persistence full_hold with no stamp yet —
            # await one fresh evaluate_inclement pass.
            return (True, "awaiting fresh storm evaluation")
        try:
            from homeassistant.util import dt as dt_util
            _age = (dt_util.now() - _inc_at).total_seconds()
        except Exception:  # noqa: BLE001
            _age = None
        if _age is None or _age > 1800:
            return (True, "awaiting fresh storm evaluation")
        # Bounded-degraded exemption: allow the precharge.
        return (False, None)

    # ── Tri-state attain phase compatibility shim ──────────────────────────
    # Historically callers/tests poked `strat._attain_active = True` to
    # force the latched path. Tri-state preserves the historical semantics:
    # reads non-inactive as True; writes True → "charging"; writes False →
    # "inactive".
    @property
    def _attain_active(self) -> bool:  # noqa: D401 — compat alias
        return self._attain_state != "inactive"

    @_attain_active.setter
    def _attain_active(self, value: bool) -> None:
        if value:
            # Default to "charging" when callers/tests assert True.
            if self._attain_state == "inactive":
                self._attain_state = "charging"
        else:
            self._attain_state = "inactive"
            self._attain_drift_logged = False

    # ── Cycle EC/HC reboot pickup — D1 attainability branch ────────────────
    def _record_attain_sample(self, now: datetime, soc: float | None) -> None:
        """Append (now, soc) to the trailing window; trim to K+1 samples.

        Called once per off-peak decision tick (only when attainability is
        eligible) to feed the projection. None SOC samples are skipped —
        an Envoy blip must not poison the rate estimate.
        """
        if soc is None:
            return
        try:
            soc_f = float(soc)
        except (TypeError, ValueError):
            return
        self._attain_soc_history.append((now, soc_f))
        # K samples + 1 = K deltas. Trim from the head.
        max_len = ATTAIN_RATE_WINDOW_TICKS + 1
        if len(self._attain_soc_history) > max_len:
            self._attain_soc_history = self._attain_soc_history[-max_len:]

    def _observed_net_charge_rate_per_hour(self) -> float | None:
        """Smoothed net charge rate in %/hour over the trailing K-tick window.

        Returns None when fewer than 2 samples are available (cold boot)
        — caller treats None as "defer one cycle, do not trigger". This is
        an end-to-end smoothing over the window: (soc_last - soc_first) /
        elapsed_hours. Equivalent to averaging per-tick deltas, but
        immune to single-tick zero-elapsed degeneracy when timestamps
        collide in tests.
        """
        hist = self._attain_soc_history
        if len(hist) < 2:
            return None
        t0, s0 = hist[0]
        t1, s1 = hist[-1]
        elapsed_s = (t1 - t0).total_seconds()
        if elapsed_s <= 0:
            return None
        return (s1 - s0) / (elapsed_s / 3600.0)

    def expected_solar_surplus_now_pct(self, now: datetime) -> float:
        """Public: time-windowed expected solar surplus (%SOC) from `now`.

        evse-offpeak-fill-release D2: a TIME-anchored "is solar replenishing"
        signal for the EV battery-drain solar gate. Wraps the FIN-2 inclement
        primitive `_expected_solar_surplus_pct` sliced to the next high-rate
        boundary. Returns ~0 at night (no daylight overlap) and real-but-low on
        a cloudy daytime — exactly the discrimination the EV phase decision
        needs. NEVER uses raw `solcast_remaining` directly for a phase call;
        the forecast is pro-rated by daylight overlap inside the primitive.
        Best-effort: any failure returns 0.0 (fail toward reserve-gated grid).
        """
        try:
            mins = self._minutes_to_high_rate_boundary(now)
            return self._expected_solar_surplus_pct(now, mins)
        except Exception:  # noqa: BLE001
            return 0.0

    def _minutes_to_high_rate_boundary(self, now: datetime) -> int | None:
        """Minutes until the next high-rate TOU transition; None if unknown."""
        if self._tou is None:
            return None
        nxt = self._tou.get_next_high_rate_transition(now)
        if nxt is None:
            return None
        target_dt, _ = nxt
        delta_s = (target_dt - now).total_seconds()
        if delta_s <= 0:
            return 0
        return int(delta_s // 60)

    # Fix-up pass: capacity helper used by the solar-informed projection.
    # Same shape as EnergyCoordinator._get_battery_capacity_kwh but lives on
    # the strategy so the predicate has no coordinator backref. Returns None
    # when capacity is unknown — caller treats expected solar surplus as 0
    # in that case (fail toward charging).
    def _battery_capacity_kwh(self) -> float | None:
        """Best-effort battery capacity in kWh; None if unknown.

        Fix-up A-HIGH-2 / C-MED-1: cache last-known-good so an Envoy
        blip (unknown/unavailable/unparseable mid-cycle) doesn't flip
        the rung-1 EV-load conversion to the static fallback. Mirrors
        EnergyCoordinator._get_battery_capacity_kwh (energy.py:1991) —
        which exists precisely to prevent this flip during arbitrage.
        """
        eid = self._get_entity("battery_capacity")
        state = self.hass.states.get(eid) if eid is not None else None
        if state is not None and state.state not in ("unknown", "unavailable"):
            try:
                raw = float(state.state)
                uom = state.attributes.get("unit_of_measurement", "")
                cap = raw if uom in ("kWh", "kwh") else raw / 1000.0
                # Cache LKG so a subsequent blip reuses this value.
                self._cached_battery_capacity_kwh = cap
                return cap
            except (ValueError, TypeError):
                pass
        # Fall back to LKG if we've ever read a real value this session.
        return getattr(self, "_cached_battery_capacity_kwh", None)

    def _expected_solar_surplus_pct(
        self, now: datetime, mins_to_boundary: int | None,
    ) -> float:
        """M4 — time-sliced solar-informed entry term.

        Fraction of the Solcast forecast (in %SOC) we expect to capture
        into the battery before the high-rate boundary. The remaining-day
        forecast is pro-rated by the OVERLAP between the [now, boundary]
        window and the remaining daylight/production window so that
        production landing AFTER the boundary cannot inflate the term
        (C2-MED-1 / C2-HIGH-1).

        Winter pre-dawn case (window crosses midnight — e.g. 23:00 →
        05:00): "remaining today" ≈ 0 overnight, so use TOMORROW's
        forecast sliced to [tomorrow_sunrise, boundary]. If neither
        forecast is available → 0 (fail toward charging).

        Conservative bias by design: SOLAR_CAPTURE_FACTOR=0.5 captures
        losses, non-battery load, and skew. We'd rather fire ATTAIN on a
        borderline morning than skip it.
        """
        if mins_to_boundary is None or mins_to_boundary <= 0:
            return 0.0
        capacity_kwh = self._battery_capacity_kwh()
        if capacity_kwh is None or capacity_kwh <= 0:
            return 0.0
        boundary_dt = now + timedelta(minutes=mins_to_boundary)

        # Daylight envelope — sunrise/sunset for the operative day.
        try:
            sunrise_today, sunset_today = self._daylight_bounds(now)
        except Exception:  # noqa: BLE001
            sunrise_today, sunset_today = (None, None)

        # Branch by whether ANY of [now, boundary] lies in remaining
        # daylight today vs requires tomorrow's forecast.
        # When boundary is BEFORE today's sunrise (winter pre-dawn window
        # closing at 05:00 with sunrise ~07:00), remaining-today is 0 and
        # we must walk to tomorrow's forecast sliced to its own sunrise.
        if (
            sunset_today is not None
            and now < sunset_today
            and boundary_dt > now
        ):
            # Some overlap with today.
            window_start = max(now, sunrise_today) if sunrise_today else now
            window_end = min(boundary_dt, sunset_today)
            overlap_h = max(0.0, (window_end - window_start).total_seconds() / 3600.0)
            remaining_h = max(
                0.001,
                (sunset_today - max(now, sunrise_today or now)).total_seconds() / 3600.0,
            ) if sunrise_today else max(
                0.001, (sunset_today - now).total_seconds() / 3600.0,
            )
            remaining_kwh = self.solcast_remaining
            if remaining_kwh is None or remaining_kwh <= 0:
                return 0.0
            fraction = min(1.0, overlap_h / remaining_h) if remaining_h > 0 else 0.0
            sliced_kwh = remaining_kwh * fraction
            expected_kwh_to_battery = sliced_kwh * SOLAR_CAPTURE_FACTOR
            return (expected_kwh_to_battery / capacity_kwh) * 100.0

        # No today-overlap: winter pre-dawn case → tomorrow forecast,
        # sliced to [tomorrow_sunrise, boundary].
        try:
            tomorrow_anchor = now + timedelta(days=1)
            sunrise_tom, sunset_tom = self._daylight_bounds(tomorrow_anchor)
        except Exception:  # noqa: BLE001
            sunrise_tom, sunset_tom = (None, None)
        tomorrow_kwh = self.solcast_tomorrow
        if (
            tomorrow_kwh is None
            or tomorrow_kwh <= 0
            or sunrise_tom is None
            or sunset_tom is None
            or boundary_dt <= sunrise_tom
        ):
            return 0.0
        window_start = sunrise_tom
        window_end = min(boundary_dt, sunset_tom)
        overlap_h = max(0.0, (window_end - window_start).total_seconds() / 3600.0)
        daylight_h = max(
            0.001, (sunset_tom - sunrise_tom).total_seconds() / 3600.0,
        )
        fraction = min(1.0, overlap_h / daylight_h)
        sliced_kwh = tomorrow_kwh * fraction
        expected_kwh_to_battery = sliced_kwh * SOLAR_CAPTURE_FACTOR
        return (expected_kwh_to_battery / capacity_kwh) * 100.0

    def _daylight_bounds(
        self, anchor: datetime,
    ) -> tuple[datetime | None, datetime | None]:
        """Return (sunrise, sunset) on the same local date as ``anchor``.

        Best-effort; falls back to a conservative
        DAYLIGHT_FALLBACK_SUNRISE_HOUR / DAYLIGHT_FALLBACK_SUNSET_HOUR
        envelope when ``sun.sun`` is unavailable OR its `next_rising` /
        `next_setting` attrs fail to parse. That fallback is the
        sun-loss behavior — this helper does NOT return None on missing
        sun; genuine exceptions from callers (wrapped `try/except`)
        yield None, and the pool treats None as "preserve v5.5.5
        off_peak-inert".
        """
        from .energy_const import (
            DAYLIGHT_FALLBACK_SUNRISE_HOUR,
            DAYLIGHT_FALLBACK_SUNSET_HOUR,
        )
        try:
            sun_state = self.hass.states.get("sun.sun") if self.hass else None
        except Exception:  # noqa: BLE001
            sun_state = None
        sunrise_iso = None
        sunset_iso = None
        if sun_state is not None:
            attrs = getattr(sun_state, "attributes", None) or {}
            sunrise_iso = attrs.get("next_rising") or attrs.get("next_dawn")
            sunset_iso = attrs.get("next_setting") or attrs.get("next_dusk")
        # P3-HIGH-2 (pass-4): sun.sun timestamps are UTC ISO; convert to
        # local before projecting onto anchor's local date, otherwise CDT
        # (UTC-5) sunset 20:15 local = 01:15Z gets projected as 01:15
        # local → the today-overlap branch never fires and the live solar
        # term collapses to 0, silently re-creating A-HIGH-2 (good-day
        # ATTAIN on every morning) in production.
        from homeassistant.util import dt as dt_util
        if sunrise_iso:
            try:
                sr = datetime.fromisoformat(str(sunrise_iso).replace("Z", "+00:00"))
                sr_local = dt_util.as_local(sr)
                sunrise = anchor.replace(
                    hour=sr_local.hour, minute=sr_local.minute,
                    second=0, microsecond=0,
                )
            except Exception:  # noqa: BLE001
                sunrise = anchor.replace(
                    hour=DAYLIGHT_FALLBACK_SUNRISE_HOUR,
                    minute=0, second=0, microsecond=0,
                )
        else:
            sunrise = anchor.replace(
                hour=DAYLIGHT_FALLBACK_SUNRISE_HOUR,
                minute=0, second=0, microsecond=0,
            )
        if sunset_iso:
            try:
                ss = datetime.fromisoformat(str(sunset_iso).replace("Z", "+00:00"))
                ss_local = dt_util.as_local(ss)
                sunset = anchor.replace(
                    hour=ss_local.hour, minute=ss_local.minute,
                    second=0, microsecond=0,
                )
            except Exception:  # noqa: BLE001
                sunset = anchor.replace(
                    hour=DAYLIGHT_FALLBACK_SUNSET_HOUR,
                    minute=0, second=0, microsecond=0,
                )
        else:
            sunset = anchor.replace(
                hour=DAYLIGHT_FALLBACK_SUNSET_HOUR,
                minute=0, second=0, microsecond=0,
            )
        return (sunrise, sunset)

    def _attain_target_boundary(
        self, now: datetime, tou_period: str,
    ) -> tuple[datetime | None, str | None, int | None]:
        """Return (boundary_dt, period_name, minutes) for the attain target.

        D1b mid-peak continuation: when in mid_peak, target re-points to the
        PEAK boundary so attain can continue covering peak.  In off_peak we
        target the next high-rate transition (mid_peak or peak — whichever
        comes first).
        """
        if self._tou is None:
            return (None, None, None)
        if tou_period == "mid_peak":
            # Walk forward looking for the next "peak" hour. Reuse hour-
            # granular scan from energy_tou's pattern.
            cursor = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
            end = cursor + timedelta(hours=24)
            while cursor <= end:
                try:
                    if self._tou.get_current_period(cursor) == "peak":
                        delta_s = (cursor - now).total_seconds()
                        return (cursor, "peak", int(delta_s // 60) if delta_s > 0 else 0)
                except Exception:  # noqa: BLE001
                    return (None, None, None)
                cursor += timedelta(hours=1)
            return (None, None, None)
        # Default: next high-rate transition (off_peak path)
        nxt = self._tou.get_next_high_rate_transition(now)
        if nxt is None:
            return (None, None, None)
        target_dt, period_name = nxt
        delta_s = (target_dt - now).total_seconds()
        mins = int(delta_s // 60) if delta_s > 0 else 0
        return (target_dt, period_name, mins)

    # ── EC strategy revision build 1 — R2 effective buffer-target seam ──
    # PLANNING_ec_energy_strategy_revision.md REV 2 F2/F5/F6 + REV 3 D-1.
    # `self._peak_buffer_target` is the operator CAP. Every DECISION read
    # of the buffer target goes through `effective_peak_buffer_target`;
    # the raw attribute is read only by the setter, the ladder validators
    # (CAP by design, Bug Class #63) and this seam. AST lint:
    # quality/tests/test_ec_strategy_revision_b1.py::
    # test_raw_peak_buffer_reads_only_in_allowlist.
    def buffer_need_window(
        self, now: datetime, tou_period: str = "off_peak",
    ) -> tuple[datetime, datetime, str] | None:
        """(start, end, season) of the attain target window when R2 sizes
        it, else None. Pure.

        The window is the one `_attain_target_boundary(now, tou_period)`
        resolves, so the season and the pre-dawn identity come from the
        WINDOW's own hour, never from "now" (I-4 season seam: Nov 30 21:00
        → Dec 1 05:00 is a winter window). `end` = first hour after the
        boundary whose period differs from the boundary's period.
        """
        if self._tou is None:
            return None
        boundary, period, _mins = self._attain_target_boundary(now, tou_period)
        if boundary is None or period is None:
            return None
        try:
            season = self._tou.get_season(boundary)
            if season not in BUFFER_NEED_SEASONS:
                return None
            if boundary.hour > BUFFER_NEED_PREDAWN_LATEST_START_HOUR:
                return None
            end = boundary
            for _ in range(24):
                if self._tou.get_current_period(end) != period:
                    break
                end = end + timedelta(hours=1)
        except Exception:  # noqa: BLE001 — unresolvable window → cap
            return None
        if end <= boundary:
            return None
        return (boundary, end, season)

    def set_window_net_load_forecast(
        self,
        key: tuple[str, int, int] | None,
        kwh: float | None,
        days: int,
        computed_at: datetime,
    ) -> None:
        """Push the R2 producer's output (EnergyCoordinator forecast task).

        ``key`` = (season, start_hour, end_hour) of the window it was
        computed for; the seam uses it only when it matches the target
        window. ``kwh`` None or ``days`` < FORECAST_PERIOD_MIX_MIN_DAYS →
        the seam fails closed to the cap.
        """
        self._window_net_forecast = {
            "key": tuple(key) if key is not None else None,
            "kwh": None if kwh is None else float(kwh),
            "days": int(days or 0),
            "computed_at": computed_at,
        }

    def _resolve_buffer_need(
        self, now: datetime, tou_period: str, cap: int,
    ) -> tuple[int, str, int | None]:
        """(effective, source, need) for the target window. See
        `effective_peak_buffer_target`. Never raises on forecast problems
        (fail closed to the cap); `_drain_target_for` is NOT guarded —
        decision paths observe its raise (same as every drain consumer)."""
        # R3b fill (REV 2 F3; REV 4 operator option A 2026-12-02): off-peak
        # only, and only while THIS tick's export_planned_today holds for a
        # summer target window. The SOLAR fill target is the summer export
        # target (100) regardless of Max Pre-Peak Fill; any GRID buy is still
        # bounded by the cap at the `_result` chokepoint
        # (`_tick_export_grid_cap`).
        if self._export_fill_applies(now, tou_period):
            return (int(self._summer_buffer_target), "export_fill", None)
        if not self._buffer_need_enabled:
            return (cap, "disabled", None)
        win = self.buffer_need_window(now, tou_period)
        if win is None:
            return (cap, "cap_window", None)
        start, end, season = win
        fc = self._window_net_forecast
        if fc is None:
            return (cap, "forecast_missing", None)
        if fc.get("key") != (season, start.hour, end.hour):
            return (cap, "forecast_other_window", None)
        kwh = fc.get("kwh")
        if kwh is None or int(fc.get("days") or 0) < FORECAST_PERIOD_MIX_MIN_DAYS:
            return (cap, "forecast_insufficient_history", None)
        try:
            age_s = (now - fc["computed_at"]).total_seconds()
        except Exception:  # noqa: BLE001 — naive/aware mix or junk → untrusted
            return (cap, "forecast_stale", None)
        if age_s > BUFFER_NEED_FORECAST_MAX_AGE_S or age_s < -BUFFER_NEED_FORECAST_MAX_AGE_S:
            return (cap, "forecast_stale", None)
        capacity = self._battery_capacity_kwh()
        if capacity is None or capacity <= 0:
            capacity = float(BATTERY_CAPACITY_KWH)
        need_pct = (
            float(self.reserve_soc)
            + float(self._buffer_need_margin) * max(0.0, float(kwh))
            / (math.sqrt(self.round_trip_efficiency) * capacity) * 100.0
        )
        need = int(math.ceil(need_pct))
        # D-LOW-4: within one target window a forecast refresh that moves
        # the need by < BUFFER_NEED_DEADBAND_PCT keeps the held value (no
        # 1-2 point reserve re-writes mid-charge). A new window re-seeds.
        held = self._buffer_need_held
        if (
            held is not None and held[0] == start
            and abs(need - held[1]) < BUFFER_NEED_DEADBAND_PCT
        ):
            need = held[1]
        else:
            self._buffer_need_held = (start, need)
        # F5: lower bound = the drain floor of the target day (WAIT/drain
        # floor can never sit above the CHARGE/HOLD target); upper = cap.
        drain_floor = int(self._drain_target_for(now))
        eff = min(int(cap), max(need, drain_floor))
        # Inclement tick floor raises the target toward the registered
        # partial-hold / pre-onset floor, but NEVER above the operator cap
        # (review D-HIGH-1: above the cap it turned a non-buying partial
        # hold into an arbitrage/attain grid buy). The reserve itself is
        # still raised to the floor by `_floor_reserve` / the fold.
        tick_floor = getattr(self, "_tick_reserve_floor", None)
        if tick_floor is not None:
            eff = min(int(cap), max(eff, int(tick_floor)))
        return (min(100, eff), "need", need)

    def effective_peak_buffer_target(
        self, now: datetime, tou_period: str = "off_peak",
    ) -> int | None:
        """THE buffer target every decision site acts on (R2 seam).

        None iff the operator cap is None. Otherwise the cap, except for a
        winter pre-dawn target window with a trusted window net-load
        forecast, where it is the need-sized value
        ``min(cap, max(need, drain_floor, inclement tick floor))`` (never above cap).
        """
        cap = self._peak_buffer_target
        if cap is None:
            return None
        return self._resolve_buffer_need(now, tou_period, int(cap))[0]

    @property
    def round_trip_efficiency(self) -> float:
        """THE battery RTE every consumer reads (build 2). Per-home rung-3
        Number; falls back to ARBITRAGE_RTE when unset/invalid."""
        v = getattr(self, "_rte", None)
        try:
            v = float(v)
        except (TypeError, ValueError):
            return float(ARBITRAGE_RTE)
        if not (0.0 < v <= 1.0):
            return float(ARBITRAGE_RTE)
        return v

    @property
    def peak_buffer_target_operator(self) -> int | None:
        """Raw operator value (display + validators)."""
        return self._peak_buffer_target

    def _stamp_effective_buffer_target(
        self, now: datetime, tou_period: str = "off_peak",
    ) -> int | None:
        """Decision-path evaluation that also stamps the diagnostics the
        status attrs read (`window_forecast_source`, need). Returns the
        same value `effective_peak_buffer_target` would."""
        cap = self._peak_buffer_target
        if cap is None:
            self._tick_effective_buffer_target = None
            self._buffer_need_source = "cap"
            self._buffer_need_value = None
            return None
        eff, source, need = self._resolve_buffer_need(now, tou_period, int(cap))
        if source == "need" and (
            self._buffer_need_source != "need" or self._buffer_need_value != need
        ):
            _LOGGER.info(
                "Buffer need (R2): effective target %d%% (cap %d%%, need %d%%)",
                eff, int(cap), need,
            )
        self._tick_effective_buffer_target = eff
        self._buffer_need_source = source
        self._buffer_need_value = need
        self._tally_buffer_need_night(now, tou_period, source)
        return eff

    def _tally_buffer_need_night(
        self, now: datetime, tou_period: str, source: str,
    ) -> None:
        """R2 fire check + zero-fire trip-wire (build 2 part A; plan F6).

        Tallies each decision-path evaluation against the winter pre-dawn
        window R2 would size (keyed by the window START). At the first
        evaluation at/after that start the night closes: a summary goes to
        ``_r2_last_night`` (status attrs), and if the LAST evaluation before
        the start had an unavailable forecast (`BUFFER_NEED_TRIPWIRE_SOURCES`)
        while the "Size Overnight Grid Fill" switch is ON, ONE summary is
        queued on ``_r2_tripwire_pending`` for EnergyCoordinator to drain
        into an NM notice (`_buffer_need_tripwire_tick`). A queue, not a
        per-tick stamp, so a re-run of determine_mode cannot erase it.
        One close per window start → at most one notice per night. Restart
        mid-night: the tally restarts (no notice for the pre-restart part);
        restart after the start: nothing to close. Never raises.
        """
        try:
            night = self._r2_night
            if night is not None and now >= night["start"]:
                alert = (
                    night["last_source"] in BUFFER_NEED_TRIPWIRE_SOURCES
                    and self._buffer_need_enabled
                )
                summary = {
                    "window_start": night["start"].isoformat(),
                    "sized_evaluations": night["sized"],
                    "unavailable_evaluations": night["unavailable"],
                    "last_source": night["last_source"],
                    "alerted": alert,
                }
                self._r2_last_night = summary
                # Build 2 shortfall trip-wire: R2 actually sized this window
                # (last evaluation before the start was a need-sized one) ->
                # watch the window for a reserve-floor grid import.
                if night["last_source"] == "need" and night.get("end"):
                    self._r2_shortfall_watch = {
                        "start": night["start"], "end": night["end"],
                        "need": night.get("last_need"),
                        "kwh": 0.0, "last_ts": None, "floor_ticks": 0,
                    }
                if alert:
                    self._r2_tripwire_pending.append(summary)
                    del self._r2_tripwire_pending[:-8]
                night = self._r2_night = None
            win = self.buffer_need_window(now, tou_period)
            if win is None:
                return
            if night is None or night["start"] != win[0]:
                night = self._r2_night = {
                    "start": win[0], "end": win[1], "sized": 0, "unavailable": 0,
                    "last_source": None,
                }
            if source == "need":
                night["sized"] += 1
                # Fix-up A-LOW-3: the need sized at THIS tally (the last
                # pre-window value), not whatever is current at close time.
                night["last_need"] = self._buffer_need_value
            elif source in BUFFER_NEED_TRIPWIRE_SOURCES:
                night["unavailable"] += 1
            night["last_source"] = source
        except Exception:  # noqa: BLE001 — diagnostics never break a decision
            _LOGGER.debug("buffer-need night tally failed", exc_info=True)

    # ── EC strategy revision build 1 — R1 pre-peak preserve (per-night latch)
    def _buffer_need_shortfall_tick(self, now: datetime, soc: float | None) -> None:
        """R2 shortfall trip-wire (build 2, operator 2026-12-02).

        Inside the watched R2-sized window: when SOC sits at the reserve
        floor (<= reserve + BUFFER_NEED_SHORTFALL_SOC_TOL_PCT) and the
        non-battery grid import exceeds BUFFER_NEED_SHORTFALL_IMPORT_KW, the
        import over the step since the previous tick (capped at
        BUFFER_NEED_SHORTFALL_MAX_DT_S) accrues as shortfall kWh. At the
        first tick at/after the window end the watch closes; a non-zero
        shortfall is stamped on ``_r2_last_shortfall`` (status attr
        ``buffer_need_last_shortfall``) and queued ONCE on
        ``_r2_shortfall_pending`` (drained into one low-severity NM by
        EnergyCoordinator, same path as the zero-fire notice). No margin
        auto-tuning. Never raises."""
        from . import energy_const as _k
        try:
            w = self._r2_shortfall_watch
            if w is None:
                return
            if now >= w["end"]:
                if w["kwh"] > 0.0:
                    summary = {
                        "window_start": w["start"].isoformat(),
                        "window_end": w["end"].isoformat(),
                        "sized_need_pct": w.get("need"),
                        "shortfall_kwh": round(float(w["kwh"]), 2),
                        "floor_ticks": w["floor_ticks"],
                    }
                    self._r2_last_shortfall = summary
                    self._r2_shortfall_pending.append(summary)
                    del self._r2_shortfall_pending[:-8]
                self._r2_shortfall_watch = None
                return
            if now < w["start"]:
                return
            last = w["last_ts"]
            w["last_ts"] = now
            if soc is None or last is None:
                return
            if float(soc) > float(self.reserve_soc) + _k.BUFFER_NEED_SHORTFALL_SOC_TOL_PCT:
                return
            snap = self._effective_import_kw()
            if snap is None or snap[0] <= _k.BUFFER_NEED_SHORTFALL_IMPORT_KW:
                return
            dt_s = min(
                max(0.0, (now - last).total_seconds()),
                float(_k.BUFFER_NEED_SHORTFALL_MAX_DT_S),
            )
            w["kwh"] += float(snap[0]) * dt_s / 3600.0
            w["floor_ticks"] += 1
        except Exception:  # noqa: BLE001 — diagnostics never break a decision
            _LOGGER.debug("buffer-need shortfall tick failed", exc_info=True)

    # ── EC strategy revision build 2 — R3b summer peak export (DTG) ──
    # PLANNING_ec_energy_strategy_revision.md REV 3 peak-guard, REV 2 F3/F7.
    # Falsifiable invariant (I-3, restated): the DTG switch is desired ON
    # only inside a summer `peak` hour (season of THAT hour), with this
    # tick's export_planned_today True, trusted SOC, and SOC above the
    # stop level + 1, where stop = max(reserve, export floor, inclement tick
    # floor, remaining-need %). Every other tick desires OFF.

    def _summer_peak_hours_left_today(self, now: datetime) -> list[datetime]:
        """Hour starts (local) of today's remaining summer `peak` hours,
        the current hour included. Season and period come from each HOUR
        (I-4), never from a caller's season argument."""
        if self._tou is None:
            return []
        out: list[datetime] = []
        h = now.replace(minute=0, second=0, microsecond=0)
        day = h.date()
        for _ in range(25):
            if h.date() != day:
                break
            if (
                self._tou.get_season(h) == "summer"
                and self._tou.get_current_period(h) == "peak"
            ):
                out.append(h)
            h = h + timedelta(hours=1)
        return out

    def _export_wear_gate_ok(self, now: datetime) -> bool:
        """Wear gate (§6, §11a): the peak EXPORT credit minus the off-peak
        refill cost (import + delivery + transmission, / RTE) must exceed the
        operator wear cost (cents/kWh). Reads the export rate (not the import
        rate) so a credit cut reaches the gate. False when no peak hour is
        left."""
        from .energy_const import PEC_FIXED_CHARGES
        hours = self._summer_peak_hours_left_today(now)
        if not hours:
            return False
        peak_rate = float(self._tou.get_export_rate(hours[0]))
        day0 = hours[0].replace(hour=0)
        offpeak = min(
            float(self._tou.get_current_rate(day0 + timedelta(hours=i)))
            for i in range(24)
        )
        refill = (
            offpeak + float(PEC_FIXED_CHARGES["delivery_per_kwh"])
            + float(PEC_FIXED_CHARGES["transmission_per_kwh"])
        ) / self.round_trip_efficiency
        return (peak_rate - refill) * 100.0 > float(self._wear_cost_cents)

    def _evaluate_export_plan(
        self, now: datetime, soc: float | None, decision: Any,
    ) -> tuple[bool, str]:
        """THE export_planned_today predicate (REV 2 F3). (planned, reason);
        the first failing leg names the reason."""
        if not self._peak_export_enabled:
            return (False, "disabled")
        if not self._dtg_configured:
            return (False, "dtg_not_configured")
        if not self._dtg_leg_healthy:
            return (False, "dtg_leg_unhealthy")
        if not self._summer_peak_hours_left_today(now):
            return (False, "no_summer_peak_today")
        if (
            getattr(decision, "hold_depth", "allow_discharge") != "allow_discharge"
            or getattr(decision, "tier", "none") in ("warn", "watch")
            or getattr(decision, "preonset_target", None) is not None
            or bool(getattr(decision, "grid_precharge", False))
        ):
            return (False, "inclement")
        if soc is None or not soc_tier_trusted(self._tick_soc_source):
            return (False, "soc_untrusted")
        if not self._export_wear_gate_ok(now):
            return (False, "wear_gate")
        return (True, "planned")

    def _export_grid_cap(self) -> int | None:
        """REV 4 A: the GRID-buy bound on an export day = the operator CAP
        (Max Pre-Peak Fill), raw by design (raw-read allowlist)."""
        cap = self._peak_buffer_target
        return None if cap is None else int(cap)

    def _export_fill_applies(self, now: datetime, tou_period: str) -> bool:
        """R3b fill-to-summer-target: off-peak only, this tick's plan True,
        and the attain target window's OWN season is summer (I-4: Sep 30
        night -> Oct 1 window is shoulder -> no fill)."""
        if tou_period != "off_peak" or not self._tick_export_planned:
            return False
        if self._tou is None:
            return False
        boundary, _p, _m = self._attain_target_boundary(now, "off_peak")
        if boundary is None:
            return False
        return self._tou.get_season(boundary) == "summer"

    def set_peak_export_forecast(
        self, day: Any, hourly: dict[int, float] | None, days: int,
        computed_at: datetime,
    ) -> None:
        """Push the summer peak hourly net-load forecast (EC forecast task).
        ``hourly`` None or ``days`` < FORECAST_PERIOD_MIX_MIN_DAYS -> the
        stop level is unresolvable and the reconciler desires OFF."""
        self._peak_export_forecast = {
            "date": day,
            "hourly": dict(hourly) if hourly else None,
            "days": int(days or 0),
            "computed_at": computed_at,
        }

    def export_stop_level(self, now: datetime) -> tuple[int | None, str]:
        """Peak-guard stop level (REV 5): max(export floor, inclement tick
        floor, reserve + need% + overshoot), need% = the remaining peak
        hours' 14-day mean net load x margin over the USABLE battery
        (sqrt(RTE) x capacity; the reserve is not usable). The current hour
        is pro-rated by the minutes left. (None, reason) = unresolvable ->
        caller desires OFF. No live-load term (REV 5: no measured effect
        with a fixed daily stop)."""
        from . import energy_const as _k
        from .energy_const import FORECAST_PERIOD_MIX_MIN_DAYS
        hours = self._summer_peak_hours_left_today(now)
        if not hours:
            return (None, "no_peak_left")
        fc = self._peak_export_forecast
        if (
            fc is None or fc.get("hourly") is None
            or fc.get("date") != now.date()
            or int(fc.get("days") or 0) < FORECAST_PERIOD_MIX_MIN_DAYS
        ):
            return (None, "export_forecast_missing")
        try:
            age_s = (now - fc["computed_at"]).total_seconds()
        except Exception:  # noqa: BLE001
            return (None, "export_forecast_stale")
        if abs(age_s) > BUFFER_NEED_FORECAST_MAX_AGE_S:
            return (None, "export_forecast_stale")
        hourly = fc["hourly"]
        fc_kwh = 0.0
        for h in hours:
            if h.hour not in hourly:
                return (None, "export_forecast_missing")
            frac = 1.0
            if h <= now:
                frac = max(
                    0.0,
                    (h + timedelta(hours=1) - now).total_seconds() / 3600.0,
                )
            fc_kwh += max(0.0, float(hourly[h.hour])) * frac
        capacity = self._battery_capacity_kwh()
        if capacity is None or capacity <= 0:
            capacity = float(BATTERY_CAPACITY_KWH)
        need_pct = int(math.ceil(
            fc_kwh * float(self._export_need_margin)
            / (math.sqrt(self.round_trip_efficiency) * capacity) * 100.0
        ))
        stop = max(
            self._export_stop_live_floors(),
            int(self.reserve_soc) + need_pct + int(_k.DTG_STOP_OVERSHOOT_PCT),
        )
        return (min(100, stop), "ok")

    def _export_stop_live_floors(self) -> int:
        """The stop's floor terms read LIVE each tick: export floor,
        reserve, inclement/tick reserve floor. Part of export_stop_level's
        rule; dtg_desired re-applies it to the held stop (fix-up D-MED-2: a
        floor raised mid-window raises the stop, never ignored)."""
        tick_floor = getattr(self, "_tick_reserve_floor", None)
        return max(
            int(self._peak_export_floor),
            int(self.reserve_soc),
            int(tick_floor or 0),
        )

    def dtg_desired(
        self, now: datetime, planned: bool, soc: float | None,
    ) -> tuple[bool, int | None, str]:
        """(desired_on, stop_level, reason) for the DTG reconciler (F7).

        REV 5: the stop is computed ONCE per local day, at the first summer
        peak tick where it resolves, and HELD for the rest of the window
        (one limit write, one ON, one OFF). Once SOC reaches the stop the
        day is done: no re-arm. RAM only: after a restart mid-window the
        stop is recomputed from the remaining window (the correct need at
        that moment)."""
        from . import energy_const as _k
        if not planned:
            return (False, None, "not_planned")
        if self._tou is None:
            return (False, None, "no_tou")
        probe = now + timedelta(seconds=max(0, int(_k.DTG_ARM_AHEAD_S)))
        in_window = False
        for t in (now, probe):
            if (
                self._tou.get_season(t) == "summer"
                and self._tou.get_current_period(t) == "peak"
            ):
                in_window = True
        if not in_window:
            return (False, None, "outside_summer_peak")
        today = now.date()
        held = getattr(self, "_export_stop_held", None)
        if held is not None and held[0] == today:
            stop = min(100, max(int(held[1]), self._export_stop_live_floors()))
        else:
            stop, why = self.export_stop_level(now)
            if stop is None:
                return (False, None, why)
            self._export_stop_held = (today, stop)
            self._export_stop_reached_day = None
        if getattr(self, "_export_stop_reached_day", None) == today:
            return (False, stop, "stop_reached_today")
        if soc is None or float(soc) <= stop + 1:
            self._export_stop_reached_day = today
            return (False, stop, "at_stop_level")
        return (True, stop, "export")

    def _decide_prepeak_preserve(
        self, soc: float | None, now: datetime, target: int | None,
        target_day_class: str | None = None,
    ) -> int | None:
        """R1 floor for this tick, or None (drain as today).

        PLANNING_ec_energy_strategy_revision.md §6 R1 + REV 2 F8. A grid
        refill is scheduled before the next window iff draining to the
        drain floor would leave the battery short of the effective target
        after the expected solar surplus: ``drain_floor + solar < target``
        (inputs are forecasts, not SOC, so no refill↔drain flap). Then the
        floor is ``min(soc, target)`` with SOC taken ONCE at latch time; the
        WAIT floor and the drain fallback apply it only above the drain
        floor (``max(drain_floor, floor)`` semantics) (I-2: reserve never below min(soc, target); no
        per-tick ratchet — morning solar does not move it).

        Latch: decided at the first tick that sees a new boundary; held
        verbatim until the boundary changes, the chunk resets (TOU into
        off_peak) or attain starts (`_r1_latch = None` at those sites).
        """
        if not self._prepeak_preserve_enabled or not self._arbitrage_enabled:
            self._r1_latch = None
            return None
        if target is None:
            return None
        bnd, _period, mins = self._attain_target_boundary(now, "off_peak")
        if bnd is None or mins is None or mins <= 0:
            return None
        latch = self._r1_latch
        same_boundary = latch is not None and latch.get("boundary") == bnd
        if same_boundary and latch.get("target") == int(target):
            return latch.get("floor")
        if soc is None:
            return latch.get("floor") if same_boundary else None
        # A refill path exists for this window only where a grid fill
        # actually runs: the arbitrage forecast gate (poor / very_poor
        # target day → CHARGE) or a pre-dawn window with no solar before it
        # (the same window R2 sizes; attain fills it nightly). Mirrors the
        # replay's `dayclass in (poor, very_poor) or pre-dawn` (§3, §6 R1).
        grid_fill_path = (
            (target_day_class is not None
             and self._forecast_gate_open(now, target_day_class))
            or self.buffer_need_window(now, "off_peak") is not None
        )
        drain_floor = int(self._drain_target_for(now))
        solar = float(self._expected_solar_surplus_pct(now, mins))
        refill = grid_fill_path and (drain_floor + solar) < float(target)
        # Never above the SOC at latch (a reserve above SOC is a park the
        # legacy paths already make at/below the drain floor; R1 only adds
        # value ABOVE the drain floor — consumers apply it only when it
        # exceeds the drain floor).
        floor = min(int(soc), int(target)) if refill else None
        # Same boundary, re-decided because the effective target moved
        # (review A-L1 / D-LOW-3) or after a restart restored the latch
        # (D-LOW-2): the floor may fall but never rises above the prior
        # latched floor (I-2: no ratchet through either seam).
        if (
            same_boundary and floor is not None
            and latch.get("floor") is not None
        ):
            floor = min(floor, int(latch["floor"]))
        self._r1_latch = {
            "boundary": bnd, "floor": floor, "soc": int(soc),
            "drain_floor": drain_floor, "solar_pct": round(solar, 1),
            "target": int(target),
        }
        _LOGGER.info(
            "Pre-peak preserve (R1) %s for boundary %s: drain floor %d%% + "
            "solar %.1f%% %s target %d%% (SOC %d%%)",
            f"ON, floor {floor}%" if floor is not None else "OFF",
            bnd.isoformat() if hasattr(bnd, "isoformat") else bnd,
            drain_floor, solar, "<" if refill else ">=", int(target), int(soc),
        )
        self._request_state_save()
        return floor

    def get_r1_latch_snapshot(self) -> dict[str, Any] | None:
        """Persisted blob for `ec_r1_preserve_latch` (review D-LOW-2)."""
        latch = self._r1_latch
        if not latch:
            return {}
        bnd = latch.get("boundary")
        return {
            "boundary": bnd.isoformat() if hasattr(bnd, "isoformat") else None,
            "floor": latch.get("floor"),
            "target": latch.get("target"),
        }

    def restore_r1_latch_snapshot(self, snap: Any) -> None:
        """Restore the R1 latch keyed by its boundary. A latch for a
        boundary that is not the current one is simply never matched."""
        if not isinstance(snap, dict) or not snap.get("boundary"):
            return
        try:
            bnd = datetime.fromisoformat(str(snap["boundary"]))
        except (TypeError, ValueError):
            return
        floor = snap.get("floor")
        target = snap.get("target")
        self._r1_latch = {
            "boundary": bnd,
            "floor": int(floor) if isinstance(floor, (int, float)) else None,
            "target": int(target) if isinstance(target, (int, float)) else None,
        }

    def _attain_target_period_at_or_above_current(
        self, now: datetime, tou_period: str, target_period: str | None,
    ) -> bool:
        """M3 — generalized boundary handoff lead trigger.

        Returns True when the period BEGINNING at the attain target
        boundary has a rate >= the current period's rate. Every boundary
        attain ever targets satisfies this (the whole point is to cover
        an upcoming high-rate window) — so this is True whenever the
        target boundary is reachable. Implemented as a property of the
        target boundary rather than a literal period-name check (per
        Pass-2 A's P2A-HIGH-1 / P2B-MED-2 — winter mid_peak boundary
        ALSO needs the 15-min lead, not only summer peak).

        Returns False conservatively when rates cannot be read; the
        regular boundary-reached fallback (mins<=0) still handles that.
        """
        if self._tou is None or target_period is None:
            return False
        try:
            season = self._tou.get_season(now)
            periods = self._tou._rates[season]["periods"]
            cur = periods.get(tou_period, {}).get("import_rate")
            tgt = periods.get(target_period, {}).get("import_rate")
            if cur is None or tgt is None:
                return False
            return float(tgt) >= float(cur)
        except Exception:  # noqa: BLE001
            return False

    def _midpeak_rate_lt_peak(self, now: datetime) -> bool:
        """D1b gate: mid_peak rate strictly less than peak rate (real rates).

        Operator: extension into mid_peak only when the rate-spread economics
        justify it. Read real rates from TOU engine — no hardcoded prices.
        Returns False conservatively when rates cannot be read.
        """
        if self._tou is None:
            return False
        try:
            season = self._tou.get_season(now)
            periods = self._tou._rates[season]["periods"]
            mp = periods.get("mid_peak", {}).get("import_rate")
            pk = periods.get("peak", {}).get("import_rate")
            if mp is None or pk is None:
                return False
            return float(mp) < float(pk)
        except Exception:  # noqa: BLE001
            return False

    def _should_attain_peak_buffer(
        self,
        soc: float | None,
        now: datetime,
        tou_period: str = "off_peak",
    ) -> tuple[bool, float | None, float | None, int | None]:
        """ENTRY predicate (fix-up pass — entry-only, not re-evaluated while latched).

        Returns (should_attain, projected_soc, observed_rate, minutes_to_boundary).

        True iff ALL of:
          1. arbitrage_enabled.
          2. peak_buffer_target set + soc not None + soc < peak_buffer_target.
          3. tou_period is off_peak (always eligible) OR mid_peak with D1b
             rate-spread gate open (mid_peak rate < peak rate). Off_peak
             additionally requires the charge window open per
             `_is_charge_window_open`.
          4. minutes_to_attain_boundary >= ATTAIN_MIN_REMAINING_MIN (30 min
             floor — operator-ratified: don't enter when actuation lag will
             eat the whole window).
          5. observed net charge rate is known (≥2 trailing samples) AND
             solar-informed projected SOC at boundary <
             peak_buffer_target. The projection now includes an expected
             solar-surplus term so good-day morning starts (winter 23:00,
             summer 08:00) don't fire when even forecast solar will deliver.

        On cold boot when the window is empty, returns (False, None, None, mins)
        — predicate DEFERS one cycle to let the window seed.

        ONLY consulted on ENTRY. Once `_attain_active=True` we do NOT call
        this — eliminating the A-CRIT-1 / B-HIGH-1 self-referential rate
        loop where attain's own grid-charge inflated K-tick rate, flipped
        predicate False, and unwound mid-charge. See `determine_mode` for
        exit conditions.

        D2-style chunk-lock gate: respect `_arbitrage_chunk_completed`
        (A-HIGH-1 / B-HIGH-2 / C-HIGH-1 — three-way convergence). After
        the guard aborts the chunk, attain stays out until the next
        off-peak chunk reset.
        """
        if not self._arbitrage_enabled:
            return (False, None, None, None)
        # EC strategy revision b1 (F2 EFF): attain entry compares against
        # the EFFECTIVE target of THIS period's attain target window.
        _eff_target = self.effective_peak_buffer_target(now, tou_period)
        if _eff_target is None or soc is None:
            return (False, None, None, None)
        if soc >= _eff_target:
            return (False, None, None, None)
        # Chunk-lock gate (A-HIGH-1 / B-HIGH-2 / C-HIGH-1).
        if self._arbitrage_chunk_completed:
            return (False, None, None, None)
        # Off_peak requires charge window open; mid_peak requires D1b gate.
        if tou_period == "off_peak":
            if not self._is_charge_window_open(now):
                return (False, None, None, None)
        elif tou_period == "mid_peak":
            if not self._midpeak_rate_lt_peak(now):
                return (False, None, None, None)
        else:
            # A-LOW-2: unknown TOU fall-through — only allow attain in
            # explicitly recognized off_peak or mid_peak periods.
            return (False, None, None, None)
        _, _period_name, mins = self._attain_target_boundary(now, tou_period)
        if mins is None or mins <= 0:
            return (False, None, None, mins)
        # Operator-ratified entry floor: don't enter with <30 min remaining;
        # actuation lag swallows the window.
        if mins < ATTAIN_MIN_REMAINING_MIN:
            return (False, None, None, mins)
        rate = self._observed_net_charge_rate_per_hour()
        if rate is None:
            return (False, None, None, mins)
        # Solar-informed projection (A-HIGH-2): observed-rate term +
        # expected-solar-surplus term. Stale/unavailable Solcast → surplus
        # collapses to 0 (fail toward charging).
        solar_surplus = self._expected_solar_surplus_pct(now, mins)
        # R7 (unified projector): attain-entry projection. NOT solar-bounded
        # — attain runs in a TOU-boundary context (extrapolate over full
        # `mins`). Preserves the pre-R7 shape byte-identical.
        if R7_USE_UNIFIED_PROJECTOR:
            _proj_att = EnergyProjector.project_soc_at_boundary(
                soc=soc,
                rate_pct_per_h=rate,
                mins=mins,
                solar_surplus_pct=solar_surplus,
                source="attain_entry",
                bound_to_solar_horizon=False,
            )
            # Attain-entry historically publishes the RAW (un-clamped)
            # projection to `_attain_projected_soc` — the clamp is a rung
            # display artifact from v5.17.4 and never applied here.
            # Preserve that (byte-identical no-op path).
            projected = (
                _proj_att.raw_soc_pct
                if _proj_att.raw_soc_pct is not None
                else soc + (mins / 60.0) * rate + solar_surplus  # R7-SINGLETON-EXEMPT: primitive-None defensive rescue
            )
            # R7.1 (I-NE3): mirror horizon from the SAME primitive call the
            # decision will consume. Cannot diverge from `projected` above.
            self._attain_projection_horizon_min = _proj_att.horizon_min
        else:
            # R7.2: delete fallbacks
            projected = soc + (mins / 60.0) * rate + solar_surplus  # R7-SINGLETON-EXEMPT: kill-switch fallback
            self._attain_projection_horizon_min = float(mins)
        self._attain_projected_soc = round(projected, 1)
        self._attain_solar_term_pct = round(solar_surplus, 1)
        if projected < _eff_target:
            return (True, projected, rate, mins)
        return (False, projected, rate, mins)

    def _get_attainability_decision(
        self,
        soc: float | None,
        now: datetime,
        target_day_class: str,
        tomorrow_class: str,
        current_mode: str | None,
        season: str,
        projected: float | None,
        rate: float | None,
        mins: int | None,
        tou_period: str = "off_peak",
        stage_note: str | None = None,
        effective_reserve: int | None = None,
        hold_depth: str = "allow_discharge",
        latched: bool = False,
    ) -> dict[str, Any]:
        """Build the ATTAIN-phase CHARGE decision dict.

        Same action shape as arbitrage CHARGE (charge_from_grid=True,
        reserve_level=peak_buffer_target). Idempotent via _result()'s
        diff-against-current state — "command once, then verify-only" while
        the latch persists across ticks (fix-up pass).

        Dead-code latch at the old location removed: marking
        `_arbitrage_chunk_completed = True` here was unreachable (caller
        only invoked this when soc < target). The proper completion
        transition now lives in `_get_attainability_hold_decision`
        emitted by `determine_mode` when the latch exits via SOC >= target.
        """
        self._arbitrage_active = True
        # EC strategy revision b1 (F2 EFF): the attain CHARGE pin.
        _eff_target = self.effective_peak_buffer_target(now, tou_period)
        # Plain-English reason — operator-mandated explicit WHY.
        boundary_str = "boundary"
        try:
            tou_target_dt, _, _m = self._attain_target_boundary(now, tou_period)
            if tou_target_dt is not None:
                boundary_str = tou_target_dt.strftime("%H:%M")
        except Exception:  # noqa: BLE001
            pass
        stage = f" ({stage_note})" if stage_note else ""
        # D1b: name the stage in the reason when continuation into mid_peak
        # targets the PEAK boundary, so reviewers + sensor narratives can
        # distinguish "off_peak attain" from "mid_peak attain covering peak".
        proj_str = f"{projected:.0f}%" if projected is not None else "?"
        rate_str = f"{rate:+.1f}%/h" if rate is not None else "?"
        mins_str = f"{mins} min" if mins is not None else "?"
        # R7.1 (I-NE3 mirrors-decision): horizon minutes come from the SAME
        # ProjectionResult the caller consumed (stored in
        # `_attain_projection_horizon_min` immediately before this call).
        # Reason string cites the primitive-provided horizon so the sensor
        # narrative cannot drift from the value baked into `projected`.
        horizon_val = self._attain_projection_horizon_min
        horizon_str = (
            f"{horizon_val:.0f} min" if horizon_val is not None else "?"
        )
        # EV-ARBITRAGE-RELEASE-IGNORES-FILL-PRIORITY-1: the "projected X <
        # target" wording is only true on the ENTRY tick, where
        # `_should_attain_peak_buffer` actually made that comparison. Once
        # latched (`latched=True`), the charge continues until SOC reaches
        # the target and the projection is NOT compared (by design — the
        # observed rate now includes attain's own grid charge, so the raw
        # projection overshoots, e.g. 129%-191% live 2026-09-28). Never
        # print "<" unless it is true; say what is happening instead.
        # LOW-3: compare on the same whole-percent value that gets printed,
        # so 79.6 vs 80 never renders as "80% < target 80%".
        target = _eff_target
        if (
            not latched
            and projected is not None
            and target is not None
            and int(f"{projected:.0f}") < int(f"{target:.0f}")
        ):
            reason = (
                f"Peak-buffer attainability{stage} — projected SOC "
                f"{proj_str} < target {target}% "
                f"at {boundary_str} (observed net rate "
                f"{rate_str} over {ATTAIN_RATE_WINDOW_TICKS} ticks, "
                f"{mins_str} remaining; projection horizon {horizon_str}; "
                f"solar consumed by house/EV loads)"
            )
        else:
            now_str = f"{soc:.0f}%" if soc is not None else "unknown"
            reason = (
                f"Charging the battery from the grid to {target}% "
                f"before {boundary_str} (now {now_str}){stage}"
            )
        floored = self._floor_reserve(
            _eff_target, effective_reserve, hold_depth,
        )
        if floored != _eff_target:
            reason += " (partial_hold floor)"
        return self._result(
            BATTERY_MODE_SELF_CONSUMPTION,
            reason,
            current_mode,
            charge_from_grid=True,
            reserve_level=floored,
            season=season,
            tomorrow_solar_class=tomorrow_class,
            arbitrage_active=True,
            arbitrage_phase=ARBITRAGE_PHASE_ATTAIN,
            target_day_class=target_day_class,
        )

    def _get_attainability_hold_decision(
        self,
        soc: float | None,
        now: datetime,
        target_day_class: str,
        tomorrow_class: str,
        current_mode: str | None,
        season: str,
        effective_reserve: int | None = None,
        hold_depth: str = "allow_discharge",
        tou_period: str = "off_peak",
    ) -> dict[str, Any]:
        """ATTAIN exit via SOC reaching target — HOLD-shaped.

        Mirrors arbitrage HOLD (charge_from_grid=False, reserve=target,
        chunk_completed=True) so the reserve stays locked at target until
        the boundary transition takes over — see arbitrage HOLD at
        :717-718 + :822-827. This is the structural fix for A-CRIT-1
        defect 3: previously, reaching target made the predicate False
        and the drain-target fallback released the buffer pre-boundary;
        now we hold.
        """
        self._arbitrage_active = True
        # EC strategy revision b1 (F2 EFF): the attain HOLD pin.
        _eff_target = self.effective_peak_buffer_target(now, tou_period)
        # Mark chunk completed so the entry predicate stays locked out.
        # The latch (`_attain_state="holding"`) is OWNED by the routing
        # logic — do NOT flip it here (Pass-2 P2A-CRIT-1: dropping the
        # latch let the drain-target fallback release the buffer on the
        # very next tick).
        self._arbitrage_chunk_completed = True
        reason = (
            f"Peak-buffer attainability HOLD — holding at target "
            f"{_eff_target}% (SOC now {soc:.0f}%); "
            f"reserve locked until boundary"
            if soc is not None
            else f"Peak-buffer attainability HOLD — locking reserve at "
                 f"{_eff_target}% until boundary"
        )
        floored = self._floor_reserve(
            _eff_target, effective_reserve, hold_depth,
        )
        if floored != _eff_target:
            reason += " (partial_hold floor)"
        return self._result(
            BATTERY_MODE_SELF_CONSUMPTION,
            reason,
            current_mode,
            charge_from_grid=False,
            reserve_level=floored,
            season=season,
            tomorrow_solar_class=tomorrow_class,
            arbitrage_active=True,
            arbitrage_phase=ARBITRAGE_PHASE_ATTAIN,
            target_day_class=target_day_class,
        )

    def _get_attainability_hold_current_decision(
        self,
        soc: float | None,
        current_mode: str | None,
        season: str,
        tomorrow_class: str,
        target_day_class: str,
    ) -> dict[str, Any]:
        """B-HIGH-3 — reboot-mid-ATTAIN HOLD-CURRENT (zero hardware commands).

        On the cold-boot K-tick warm-up after restarting while the Enphase
        was mid-charge (charge_from_grid ON + reserve 80), the old code
        fell through to the drain/hold fallback which read cfg=ON and
        emitted `switch.turn_off` plus a reserve drop — exactly the
        unwind the cycle exists to prevent.

        This path emits a decision dict with NO actions (empty list) and
        records no command intent, so `_result`'s normal idempotent
        comparison can't accidentally toggle anything. Reviewer B's note
        captured in the live-validation table.
        """
        reason = (
            "Peak-buffer attainability — post-reboot HOLD CURRENT "
            "(K-tick rate-window warm-up; preserving in-flight Enphase "
            "state, no commands issued)"
        )
        # P2A-MED-3: update _last_mode/_last_reason/_arbitrage_phase so
        # get_status() reflects the current phase/reason (do not bypass).
        self._arbitrage_active = True
        self._last_mode = current_mode or BATTERY_MODE_SELF_CONSUMPTION
        self._last_reason = reason
        self._arbitrage_phase = ARBITRAGE_PHASE_ATTAIN
        # EC storm/blind Stage A fix-up (Review D HIGH-1): this return
        # bypasses `_result`, so a registered tick floor would never reach
        # `_reserve_action` (INV-1 leak via the EVSE overlay append, which
        # composes from the stamp/ledger). When a floor is registered,
        # route it through `_reserve_action` RAISE-ONLY: the requested
        # level is max(floor, live write-leg reserve), so an in-flight
        # charge reserve (e.g. 80) is never lowered (deadband → no
        # action, stamp = hardware value) and a below-floor reserve is
        # raised to the floor. No floor → no call: byte-identical.
        _actions: list[dict[str, Any]] = []
        _floor = self._tick_reserve_floor
        if _floor is not None:
            _hw = self._get_state_float(self._get_entity(
                "reserve_soc_number", DEFAULT_RESERVE_SOC_ENTITY,
                role="write",
            ))
            # Review D re-pass D-MED-1 (pre-cycle): unreadable write leg →
            # fall back to the stamp, then the KV-restored ledger, and
            # deadband against that base so an in-flight charge reserve is
            # never lowered and nothing re-sends per tick.
            from . import energy_const as _ec  # noqa: PLC0415
            _desired = self._last_reserve_level_desired
            _db = _ec.RESERVE_DISPATCH_DEADBAND_PCT
            # Trusted local witness (evidence only — never the target).
            _local = None
            _wv = getattr(self, "_write_verifier", None)
            if _wv is not None:
                try:
                    _local, _ = _wv.trusted_local_reserve(
                        self,
                        _desired if _desired is not None else _floor,
                        _wv._read_soc_via_resolver(self),  # noqa: SLF001
                    )
                except Exception:  # noqa: BLE001
                    _local = None
            if _ec.RESERVE_ATTAIN_BASE_INTENT_ENABLED:
                # EC reserve oracle phase 2 D1.4 (R2-H3 / RG-M2, fix-up
                # HIGH-1): the base is URA intent. The prior desire is kept
                # when it is <= the floor or CONFIRMED (landed request or
                # the trusted local within the deadband of it). Otherwise
                # it is not re-asserted: the base falls back to the
                # pre-cycle hardware read (which also keeps a desire adopted
                # from hardware after a reboot), else the prior desire
                # (never the KV ledger). No desire (post-reboot) → pre-cycle
                # order. Level is always >= floor.
                _last_ok = self._reserve_last_ok_value

                def _near(v):
                    return v is not None and abs(v - _desired) < _db

                if _desired is not None:
                    if (
                        _desired <= _floor
                        or _near(_last_ok)
                        or _near(_local)
                    ):
                        _base = _desired
                    elif _hw is not None:
                        _base = _hw
                    else:
                        # Round-2 HIGH-1: no evidence either way (write leg
                        # and local unreadable) → keep the prior desire
                        # (pre-cycle order). An evidence-free floor here
                        # would be re-stamped as the desire and then count
                        # as "<= floor", lowering an in-flight reserve.
                        _base = _desired
                elif _hw is not None:
                    _base = _hw
                else:
                    _base = self._last_reserve_level
            elif _hw is not None:
                _base = _hw
            elif _desired is not None:
                _base = _desired
            else:
                _base = self._last_reserve_level
            _level = int(max(_floor, _base)) if _base is not None else _floor
            # Fix-up MED-A: a readable write leg OR a trusted local witness
            # → D1.3 decides (deadband against local); neither → pre-cycle
            # deadband against the base (nothing re-sends per tick).
            _readable = _hw is not None or (
                _local is not None and _ec.RESERVE_ATTAIN_BASE_INTENT_ENABLED
            )
            _, _act = self._reserve_action(
                _level, compare_to=None if _readable else _base,
            )
            if _act is not None:
                _actions.append(_act)
        return {
            "mode": current_mode or BATTERY_MODE_SELF_CONSUMPTION,
            "reason": reason,
            "actions": _actions,
            "soc": soc,
            "solar_production": self.solar_production,
            "net_power": self.net_power,
            "battery_power": self.battery_power,
            "solar_day_class": self.classify_solar_day(),
            "tomorrow_solar_class": tomorrow_class,
            # EC-INCLEMENT-LEFTOVERS D5: same rule as `_result` — a degraded
            # (Envoy-blind) tick must not report the Envoy available, or
            # `_track_envoy_availability` resets its outage count and the
            # "Envoy Offline" page never fires.
            "envoy_available": bool(
                getattr(self, "_degraded_telemetry_source", None) is None
            ),
            "season": season,
            "arbitrage_active": True,
            "arbitrage_enabled": self._arbitrage_enabled,
            "arbitrage_phase": ARBITRAGE_PHASE_ATTAIN,
            "target_day_class": target_day_class,
            "reserve_soc": self.reserve_soc,
        }

    def reset_arbitrage_chunk(self, reason: str = "off_peak entry") -> None:
        """Reset the per-chunk lock + recheck flag.

        Caller — typically EnergyCoordinator on TOU transition INTO
        off_peak. Used so each off-peak chunk gets exactly one CHARGE
        attempt (no oscillation if forecast wobbles or SOC dips post-
        completion).
        """
        if (
            self._arbitrage_chunk_completed
            or self._chunk_recheck_done
            or self._arbitrage_guard_aborted_at
        ):
            _LOGGER.info("Arbitrage chunk reset (%s)", reason)
        self._arbitrage_chunk_completed = False
        self._chunk_recheck_done = False
        # v4.5.0.2: clear guard diagnostic on chunk reset so each chunk's
        # state is fresh.
        self._arbitrage_guard_aborted_at = None
        self._arbitrage_guard_aborted_kw = None
        self._arbitrage_guard_consecutive_trips = 0
        # Cycle EC/HC reboot pickup: attainability rate window is
        # per-chunk by design. Each off-peak chunk resets the trailing
        # SOC samples so a stale (yesterday's) rate cannot influence
        # the new chunk's projection.
        self._attain_soc_history.clear()
        # Fix-up pass: latch is per-chunk. New off-peak chunk → fresh
        # entry decision. M5: also reset drift-log gate + tick counter +
        # cfg-observed-on latch (P3-HIGH-3).
        self._attain_state = "inactive"
        self._attain_drift_logged = False
        self._attain_charging_ticks = 0
        self._attain_cfg_observed_on = False
        # R1 (F8): a new off-peak chunk re-decides the preserve latch.
        self._r1_latch = None

    # ── Fix-up pass 3 — tri-state attain branch (shared off_peak + mid_peak D1b)
    def _adopt_attain_state_from_hardware(
        self,
        soc: float | None,
        now: datetime,
        tou_period: str,
    ) -> str:
        """M2 — derive attain state from observable hardware on first tick.

        Reads the LIVE charge_from_grid switch + current reserve + SOC +
        TOU period to classify into {"inactive","charging","holding",
        "release"}. Called exactly once per process boot (the first time
        any attain branch evaluates). "release" is a sentinel: caller
        invokes the normal release path (turn_off + reserve restore) when
        we boot mid-charge but outside any valid charge window (e.g. boot
        landed during peak).

        Skips the K-tick warm-up requirement for ADOPTION specifically —
        we trust hardware state more than a stale RAM-only latch.
        """
        # Read the live cfg switch state.
        # H1 (2026-07-13): command-state read → same leg as writes (W-5).
        cfg = self._get_state_bool(
            self._get_entity(
                "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                role="write",
            )
        )
        # P3-HIGH-4 (pass-4): cfg unknown/unavailable at boot → DEFER
        # adoption WITHOUT consuming the once-latch. The Enphase cloud
        # switch can lag minutes behind the local Envoy poll at boot;
        # previously, None was coerced to "inactive", the once-latch was
        # consumed, and once the switch loaded ON the drain fallback
        # commanded turn_off + reserve drop — the B-HIGH-3 unwind with
        # recovery permanently spent. Sentinel "defer" tells the caller
        # to leave the latch unconsumed and retry next tick.
        if cfg is None:
            return "defer"
        if cfg is False:
            # Definitive cfg OFF — fall through to normal cold-boot path.
            return "inactive"

        # cfg ON post-reboot — classify by window/period/SOC.
        target_dt, target_period, mins = self._attain_target_boundary(now, tou_period)
        in_off_peak_window = (
            tou_period == "off_peak"
            and self._is_charge_window_open(now)
        )
        in_midpeak_window = (
            tou_period == "mid_peak"
            and self._midpeak_rate_lt_peak(now)
            and self._tou is not None
            and self._tou.peak_ahead_before_offpeak(now)
        )

        # EC strategy revision b1 (F2 EFF, restart adoption): a raw cap of
        # 90 here would re-arm a winter grid charge after a reboot that the
        # need-sized target (e.g. 37%) has already met. This holds on the
        # boot tick because EnergyCoordinator.async_setup primes the window
        # forecast (`_prime_buffer_need_forecast`) before the decision timer
        # starts (review B-M1); with no history the seam fails closed to
        # the cap (today's behaviour).
        _eff_target = self.effective_peak_buffer_target(now, tou_period)
        # SOC >= target with a boundary ahead → HOLD adoption.
        if (
            soc is not None
            and _eff_target is not None
            and soc >= _eff_target
            and mins is not None
            and mins > 0
            and (in_off_peak_window or in_midpeak_window)
        ):
            return "holding"
        # SOC < target inside an active charge window → CHARGING adoption.
        if (
            soc is not None
            and _eff_target is not None
            and soc < _eff_target
            and mins is not None
            and mins > 0
            and (in_off_peak_window or in_midpeak_window)
        ):
            return "charging"
        # cfg ON but no valid window (e.g. boot landed during peak) →
        # orderly release.
        return "release"

    def _maybe_run_reboot_recovery(
        self,
        soc: float | None,
        now: datetime,
        tou_period: str,
        target_day_class: str,
        tomorrow_class: str,
        current_mode: str | None,
        season: str,
        effective_reserve: int | None = None,
        hold_depth: str = "allow_discharge",
    ) -> dict[str, Any] | None:
        """M2 driver: invoke adoption exactly once post-boot.

        Returns a decision dict (orderly-release path) or None to let the
        caller continue with the routing logic. Side-effect: sets
        `_attain_state` from hardware on first invocation.
        """
        if self._attain_reboot_recovered:
            return None
        adopted = self._adopt_attain_state_from_hardware(soc, now, tou_period)
        # P3-HIGH-4: cfg None/unavailable at boot → defer adoption WITHOUT
        # consuming the once-latch; retry next tick. Only consume the
        # latch on a definitive on/off read. Emit HOLD-CURRENT (zero
        # actions) so the caller does not fall through to the drain
        # fallback and unwind an in-flight charge.
        if adopted == "defer":
            _LOGGER.debug(
                "Attainability reboot recovery: cfg switch unavailable; "
                "deferring adoption (latch unconsumed, no commands)"
            )
            return self._get_attainability_hold_current_decision(
                soc=soc, current_mode=current_mode, season=season,
                tomorrow_class=tomorrow_class,
                target_day_class=target_day_class,
            )
        self._attain_reboot_recovered = True
        if adopted == "inactive":
            self._attain_state = "inactive"
            return None
        if adopted == "release":
            # Orderly release via the normal release path: emit a
            # charge_from_grid=False + reserve restore decision, log
            # operator-visible WARN. Distinct from the drain-fallback's
            # incidental unwind.
            _LOGGER.warning(
                "Attainability reboot recovery: charge_from_grid was ON "
                "but boot landed outside any valid attain window "
                "(tou_period=%s, soc=%s) — orderly release: turning OFF + "
                "restoring reserve",
                tou_period, soc,
            )
            self._attain_state = "inactive"
            floored = self._floor_reserve(
                self.reserve_soc, effective_reserve, hold_depth,
            )
            reason = (
                "Peak-buffer attainability — reboot recovery: "
                "orderly release (boot landed outside charge window)"
            )
            if floored != self.reserve_soc:
                reason += " (partial_hold floor)"
            return self._result(
                BATTERY_MODE_SELF_CONSUMPTION,
                reason,
                current_mode,
                charge_from_grid=False,
                reserve_level=floored,
                season=season,
                tomorrow_solar_class=tomorrow_class,
                arbitrage_active=False,
                arbitrage_phase=ARBITRAGE_PHASE_NA,
                target_day_class=target_day_class,
            )
        # Adopted as charging or holding — set state, caller routes.
        self._attain_state = adopted
        _LOGGER.info(
            "Attainability reboot recovery: hardware shows cfg=ON, "
            "adopting state=%s (soc=%s, tou_period=%s)",
            adopted, soc, tou_period,
        )
        return None

    def _run_attain_branch(
        self,
        soc: float | None,
        now: datetime,
        tou_period: str,
        target_day_class: str,
        tomorrow_class: str,
        current_mode: str | None,
        season: str,
        effective_reserve: int | None = None,
        hold_depth: str = "allow_discharge",
    ) -> dict[str, Any] | None:
        """Run the tri-state attain decision flow (M1).

        Routing order — operator-mandated:
          0. Reboot recovery (M2) — on first decision tick after boot,
             derive `_attain_state` from observable hardware. May emit an
             orderly-release decision if cfg ON but no valid window.
          1. ``holding`` → return HOLD decision EVERY TICK (reserve pinned
             at target, charge_from_grid OFF). Routed BEFORE the entry
             predicate AND the chunk-lock check. Exits via boundary
             handoff (M3) OR charge window close. SOC sagging below target
             while holding STAYS holding (reserve pins it).
          2. ``charging`` → verify-only maintenance. Transition to
             ``holding`` when SOC >= target. M5 drift policy applies.
          3. ``inactive`` → entry predicate (with solar term + floor + rate
             gate) may fire. Sets state=charging on entry.

        Returns the decision dict to emit, OR None when the caller should
        fall through to the default branch.
        """
        # ---- M2: reboot recovery (runs exactly once per process boot) --
        recovery = self._maybe_run_reboot_recovery(
            soc, now, tou_period, target_day_class, tomorrow_class,
            current_mode, season,
            effective_reserve=effective_reserve, hold_depth=hold_depth,
        )
        if recovery is not None:
            return recovery

        # Always record the sample so the trailing window seeds.
        self._record_attain_sample(now, soc)

        # ---- Route HOLDING first (before predicate + chunk-lock) -------
        if self._attain_state == "holding":
            # M7 (P2A-MED-2 / P2B-MED-3): re-verify D1b rate gate every
            # tick when holding through mid_peak. Rate-schedule shift
            # (rare) → orderly release.
            if tou_period == "mid_peak" and not self._midpeak_rate_lt_peak(now):
                _LOGGER.info(
                    "Attainability HOLDING released — mid_peak rate gate "
                    "closed (rate schedule shift); orderly release"
                )
                self._attain_state = "inactive"
                return None
            # Boundary lookahead + handoff lead.
            _, target_period, mins = self._attain_target_boundary(now, tou_period)
            # Window closed (boundary reached / past) → orderly release.
            if mins is None or mins <= 0:
                self._attain_state = "inactive"
                return None
            # M3 generalized handoff lead — applies whenever target
            # boundary's period rate >= current period rate.
            # P3-HIGH-1 (pass-4 fix): keep state="holding" through the lead
            # window. Previously this dropped to "inactive" on first
            # crossing, leaving the next 2-3 pre-boundary ticks to route
            # INACTIVE → chunk-lock blocks entry → drain-target fallback
            # commanded reserve_level=drain_target, releasing the buffer
            # in the last 10-15 min — re-creating C2-CRIT-1 inside the lead.
            # The HOLD decision continues every tick; the boundary itself
            # flips the TOU branch which takes over, and the next off_peak
            # entry resets state via reset_arbitrage_chunk.
            if (
                mins <= ATTAIN_PEAK_HANDOFF_LEAD_MIN
                and self._attain_target_period_at_or_above_current(
                    now, tou_period, target_period,
                )
            ):
                _LOGGER.info(
                    "Attainability HOLDING handoff (%dm to %s ≤ %dm lead): "
                    "reserve stays at target until boundary takes over",
                    mins, target_period or "?", ATTAIN_PEAK_HANDOFF_LEAD_MIN,
                )
                return self._get_attainability_hold_decision(
                    soc=soc, now=now,
                    target_day_class=target_day_class,
                    tomorrow_class=tomorrow_class,
                    current_mode=current_mode, season=season,
                    effective_reserve=effective_reserve, hold_depth=hold_depth,
                    tou_period=tou_period,
                )
            # Persistent HOLD: re-emit every tick (charge_from_grid=False
            # via _result, reserve pinned at target). _result is
            # idempotent — no repeated commands if already commanded.
            return self._get_attainability_hold_decision(
                soc=soc, now=now,
                target_day_class=target_day_class,
                tomorrow_class=tomorrow_class,
                current_mode=current_mode, season=season,
                effective_reserve=effective_reserve, hold_depth=hold_depth,
                tou_period=tou_period,
            )

        # ---- Route CHARGING (after holding-first) -----------------------
        if self._attain_state == "charging":
            # Transition to holding when SOC reaches target.
            # EC strategy revision b1 (F2 EFF): the latch exits at the
            # EFFECTIVE target of this period's window.
            _eff_target = self.effective_peak_buffer_target(now, tou_period)
            if (
                soc is not None
                and _eff_target is not None
                and soc >= _eff_target
            ):
                _LOGGER.info(
                    "Attainability HOLDING entered: SOC %.0f%% reached target %d%%; "
                    "reserve held at target until boundary",
                    soc, _eff_target,
                )
                self._attain_state = "holding"
                self._arbitrage_chunk_completed = True
                self._attain_drift_logged = False
                return self._get_attainability_hold_decision(
                    soc=soc, now=now,
                    target_day_class=target_day_class,
                    tomorrow_class=tomorrow_class,
                    current_mode=current_mode, season=season,
                    effective_reserve=effective_reserve, hold_depth=hold_depth,
                    tou_period=tou_period,
                )
            # Chunk lock raised elsewhere → drop to inactive, fall through.
            if self._arbitrage_chunk_completed:
                self._attain_state = "inactive"
                return None
            # M7 (P2A-MED-2 / P2B-MED-3): re-verify D1b rate gate while
            # charging through mid_peak.
            if tou_period == "mid_peak" and not self._midpeak_rate_lt_peak(now):
                _LOGGER.info(
                    "Attainability CHARGING released — mid_peak rate gate "
                    "closed (rate schedule shift); orderly release"
                )
                self._attain_state = "inactive"
                return None
            # Compute boundary for handoff + reason narrative.
            _, target_period, mins = self._attain_target_boundary(now, tou_period)
            if mins is None or mins <= 0:
                self._attain_state = "inactive"
                return None
            # M3 generalized boundary-handoff lead.
            if (
                mins <= ATTAIN_PEAK_HANDOFF_LEAD_MIN
                and self._attain_target_period_at_or_above_current(
                    now, tou_period, target_period,
                )
            ):
                _LOGGER.info(
                    "Attainability CHARGING handoff (%dm to %s ≤ %dm lead): "
                    "transition to HOLDING for boundary takeover",
                    mins, target_period or "?", ATTAIN_PEAK_HANDOFF_LEAD_MIN,
                )
                self._attain_state = "holding"
                return self._get_attainability_hold_decision(
                    soc=soc, now=now,
                    target_day_class=target_day_class,
                    tomorrow_class=tomorrow_class,
                    current_mode=current_mode, season=season,
                    effective_reserve=effective_reserve, hold_depth=hold_depth,
                    tou_period=tou_period,
                )
            # Guard re-check while charging.
            snap = self._effective_import_kw()
            # v5.17.5 fix-up 4 D-MED-1: treat snap=None (net_power
            # unreadable) as FAIL-CLOSED while telemetry is degraded.
            # Mirrors the LKG blip-latch pattern at energy.py:3958
            # (`_last_known_grid_charge_on`) — cannot-read becomes
            # assume-trip when charge intent is active. Under healthy
            # telemetry, snap=None keeps the pre-existing behavior
            # (streak reset, keep CHARGE) since a single Envoy blip
            # inside a legitimate charge should not abort.
            if (
                snap is None
                and getattr(self, "_degraded_telemetry_source", None)
                is not None
            ):
                try:
                    logged = self.__dict__.setdefault(
                        "_attain_blind_guard_logged", set()
                    )
                    key = self._degraded_telemetry_source
                    if key not in logged:
                        _LOGGER.warning(
                            "Attainability continuation FAIL-CLOSED: "
                            "net_power_w unreadable while telemetry-blind "
                            "(soc_source=%s) — releasing latch to HOLD "
                            "(refusing to keep CHARGE without a live "
                            "panel reading)",
                            key,
                        )
                        logged.add(key)
                except Exception:  # noqa: BLE001
                    pass
                self._attain_state = "holding"
                return self._get_attainability_hold_decision(
                    soc=soc, now=now,
                    target_day_class=target_day_class,
                    tomorrow_class=tomorrow_class,
                    current_mode=current_mode, season=season,
                    effective_reserve=effective_reserve,
                    hold_depth=hold_depth,
                    tou_period=tou_period,
                )
            if snap is not None and snap[0] > self._arbitrage_grid_import_guard_kw:
                effective_kw, net_kw, batt_charge_kw = snap
                self._arbitrage_guard_consecutive_trips += 1
                if (
                    self._arbitrage_guard_consecutive_trips
                    >= ARBITRAGE_GUARD_CONSECUTIVE_TRIPS_TO_LOCK
                ):
                    from homeassistant.util import dt as dt_util
                    self._arbitrage_chunk_completed = True
                    self._arbitrage_guard_aborted_at = dt_util.now().isoformat()
                    self._arbitrage_guard_aborted_kw = effective_kw
                    self._attain_state = "inactive"
                    _LOGGER.warning(
                        "Attainability CHARGE aborted by grid-import guard: "
                        "effective_import=%.1f kW (net=%.1f, battery_charge=%.1f) "
                        "exceeds %.1f kW on %d consecutive ticks. Chunk locked "
                        "(will retry next off-peak chunk).",
                        effective_kw, net_kw, batt_charge_kw,
                        self._arbitrage_grid_import_guard_kw,
                        self._arbitrage_guard_consecutive_trips,
                    )
                    return None
                # under N consecutive — keep CHARGE (one tick to absorb lag).
            else:
                self._arbitrage_guard_consecutive_trips = 0

            # M5: operator/Enphase drift policy. While we are charging,
            # if the cfg switch transitions ON→OFF (operator manual flip
            # or Enphase revert), DO NOT fight it — log once, transition
            # to inactive + chunk-lock; retry next chunk.
            #
            # P3-HIGH-3 (pass-4): use TRANSITION detection, not
            # absence-of-ON. The previous ">3 ticks and cfg not ON" check
            # conflated actuation lag with drift — when the measured
            # ~35-min Enphase cloud envelope exceeded our 15-min
            # threshold, every real ATTAIN self-aborted ~20 min in and
            # chunk-locked before the cfg ever read ON. The chunk's
            # natural end (boundary / SOC≥target / window close / guard)
            # bounds the wait, so no tick-counter self-abort is needed:
            # we only treat cfg=False as drift after we have OBSERVED
            # cfg=True at least once while charging.
            self._attain_charging_ticks += 1
            # H1 (2026-07-13): command-state read → same leg as writes (W-5).
            cfg = self._get_state_bool(
                self._get_entity(
                    "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                    role="write",
                )
            )
            if cfg is True:
                self._attain_cfg_observed_on = True
            elif cfg is False and self._attain_cfg_observed_on:
                # Real ON→OFF transition: operator wins.
                if not self._attain_drift_logged:
                    _LOGGER.warning(
                        "Attainability CHARGING — observed charge_from_grid "
                        "ON→OFF transition after %d ticks (operator manual "
                        "flip or Enphase revert). Operator wins; "
                        "transitioning to inactive + chunk-lock. Will retry "
                        "next off-peak chunk.",
                        self._attain_charging_ticks,
                    )
                    self._attain_drift_logged = True
                self._attain_state = "inactive"
                self._attain_charging_ticks = 0
                self._attain_cfg_observed_on = False
                self._arbitrage_chunk_completed = True
                return None

            # Verify-only re-emit (idempotent via _result()'s diff).
            rate = self._observed_net_charge_rate_per_hour()
            # B-HIGH-3 / P2A-CRIT-2: post-reboot warm-up — when we are
            # latched in charging but the K-tick rate window has not yet
            # filled (rate is None), emit HOLD-CURRENT (zero actions) so
            # we never unwind an in-flight Enphase charge while the
            # window seeds. The M2 hardware-derived state adoption already
            # set us to "charging" before this point (or the test injected
            # the state directly).
            if rate is None:
                _LOGGER.info(
                    "Attainability latched + post-reboot warm-up "
                    "(K-tick rate window reseeding) — HOLD CURRENT, "
                    "no Enphase commands this tick"
                )
                return self._get_attainability_hold_current_decision(
                    soc=soc, current_mode=current_mode, season=season,
                    tomorrow_class=tomorrow_class,
                    target_day_class=target_day_class,
                )
            stage_note = (
                "mid_peak→peak coverage" if tou_period == "mid_peak" else None
            )
            solar_surplus = self._expected_solar_surplus_pct(now, mins)
            # R7 (unified projector): attain hold-current projection.
            # Same shape as attain-entry (not solar-bounded). Preserves
            # the `None` fall-through when soc or rate is None.
            if R7_USE_UNIFIED_PROJECTOR:
                _proj_hc = EnergyProjector.project_soc_at_boundary(
                    soc=soc,
                    rate_pct_per_h=rate,
                    mins=mins,
                    solar_surplus_pct=solar_surplus,
                    source="attain_hold_current",
                    bound_to_solar_horizon=False,
                )
                projected = _proj_hc.raw_soc_pct  # None when blind
                # R7.1 (I-NE3): update stored observability from the SAME
                # ProjectionResult the decision consumes. Prior to R7.1 this
                # site left `_attain_projected_soc` frozen at the entry-time
                # value (stale-text class — e.g. "153% < 80%" surviving on
                # the sensor long after the decision moved on).
                if projected is not None:
                    self._attain_projected_soc = round(projected, 1)
                    self._attain_solar_term_pct = round(solar_surplus, 1)
                    self._attain_projection_horizon_min = _proj_hc.horizon_min
                else:
                    # Blind (soc=None): "?" projection must not sit beside a
                    # concrete horizon — blank the mirror symmetrically.
                    self._attain_projection_horizon_min = None
            else:
                # R7.2: delete fallbacks
                projected = (
                    soc + (mins / 60.0) * rate + solar_surplus  # R7-SINGLETON-EXEMPT: kill-switch fallback
                    if soc is not None and rate is not None else None
                )
                if projected is not None:
                    self._attain_projected_soc = round(projected, 1)
                    self._attain_solar_term_pct = round(solar_surplus, 1)
                self._attain_projection_horizon_min = float(mins)
            return self._get_attainability_decision(
                soc=soc, now=now,
                target_day_class=target_day_class,
                tomorrow_class=tomorrow_class,
                current_mode=current_mode, season=season,
                projected=projected, rate=rate, mins=mins,
                tou_period=tou_period, stage_note=stage_note,
                effective_reserve=effective_reserve, hold_depth=hold_depth,
                latched=True,
            )

        # ---- Route INACTIVE — entry predicate may fire -----------------
        should_attain, projected, rate, mins = self._should_attain_peak_buffer(
            soc, now, tou_period=tou_period,
        )
        if not should_attain:
            return None
        # v5.17.5 B-CRIT-1: refuse FRESH attain entry on degraded
        # telemetry. Already-latched charges (state=="charging"/"holding"
        # above) are not re-checked here because they short-circuited
        # earlier in this method.
        if self._degraded_entry_refused("attain_entry"):
            return None
        # v5.17.5 B-CRIT-2: fail closed if the breaker guard cannot read
        # live net power on degraded telemetry.
        if self._breaker_guard_fail_closed_on_blind("attain_entry"):
            return None
        # Guard precedence on entry.
        snap = self._effective_import_kw()
        if snap is not None and snap[0] > self._arbitrage_grid_import_guard_kw:
            effective_kw, net_kw, batt_charge_kw = snap
            self._arbitrage_guard_consecutive_trips += 1
            if (
                self._arbitrage_guard_consecutive_trips
                >= ARBITRAGE_GUARD_CONSECUTIVE_TRIPS_TO_LOCK
            ):
                from homeassistant.util import dt as dt_util
                self._arbitrage_chunk_completed = True
                self._arbitrage_guard_aborted_at = dt_util.now().isoformat()
                self._arbitrage_guard_aborted_kw = effective_kw
                _LOGGER.warning(
                    "Attainability entry aborted by grid-import guard: "
                    "effective_import=%.1f kW (net=%.1f, battery_charge=%.1f) "
                    "exceeds %.1f kW on %d consecutive ticks. Chunk locked "
                    "(will retry next off-peak chunk).",
                    effective_kw, net_kw, batt_charge_kw,
                    self._arbitrage_grid_import_guard_kw,
                    self._arbitrage_guard_consecutive_trips,
                )
                return None
            # under N — still enter to absorb battery-CT lag.
        else:
            self._arbitrage_guard_consecutive_trips = 0

        # Enter charging state + emit first CHARGE (log on entry only —
        # A-LOW-1 — no per-tick spam while latched).
        self._attain_state = "charging"
        # R1 (F8): attain actually started → the per-night preserve latch
        # is re-decided on the next tick that reaches it.
        self._r1_latch = None
        self._attain_drift_logged = False
        self._attain_charging_ticks = 1
        self._attain_cfg_observed_on = False
        stage_note = (
            "mid_peak→peak coverage" if tou_period == "mid_peak" else None
        )
        _LOGGER.info(
            "Attainability ENTERED%s: projected SOC %.0f%% < target %d%% at "
            "boundary (rate=%+.1f%%/h, %dm left)",
            f" [{stage_note}]" if stage_note else "",
            projected if projected is not None else float("nan"),
            self.effective_peak_buffer_target(now, tou_period) or -1,
            rate if rate is not None else float("nan"),
            mins if mins is not None else -1,
        )
        return self._get_attainability_decision(
            soc=soc, now=now,
            target_day_class=target_day_class,
            tomorrow_class=tomorrow_class,
            current_mode=current_mode, season=season,
            projected=projected, rate=rate, mins=mins,
            tou_period=tou_period, stage_note=stage_note,
            effective_reserve=effective_reserve, hold_depth=hold_depth,
        )

    def determine_mode(
        self,
        tou_period: str,
        season: str = "summer",
        now: datetime | None = None,
        tou_transition_into: str | None = None,
        ev_load_w: float | None = None,
    ) -> dict[str, Any]:
        """Determine optimal battery mode based on TOU period and conditions.

        Uses self_consumption mode exclusively with reserve level as primary control.
        In self_consumption the battery covers house load only; URA does not
        export battery energy to the grid today. Enphase DOES expose a cloud
        Discharge-To-Grid schedule
        (`switch.battery_wall_iq_battery_hacs_discharge_to_grid_schedule`),
        which URA does not yet use (R3b in
        PLANNING_ec_energy_strategy_revision.md, gated on the B0 supervised
        test). Savings mode is not used: it replaces URA's algorithm with
        Enphase's.

        Season matters: shoulder/winter have no peak period, so mid-peak IS the
        highest-rate window.  Battery should discharge during mid-peak in those
        seasons rather than holding for a peak that never comes.

        v4.5.0 D1 added:
            now — current time, used by the phase machine for charge-window
                math. Defaults to dt_util.now().
            tou_transition_into — if EnergyCoordinator's
                `_tou.check_period_transition()` returned a new period name,
                pass it here. When it equals "off_peak" the per-chunk
                arbitrage lock (`_arbitrage_chunk_completed` + recheck flag)
                resets. Storm/disconnect/peak/mid_peak rows of the state
                matrix are unchanged — drain-target rows are byte-for-byte
                identical to v4.3.4 when arbitrage is OFF.

        Returns dict with: mode, reason, actions (list of service calls to make).
        v4.5.0 also includes `arbitrage_phase`, `target_day_class` keys.
        """
        # dp-drain-target-value-stamp — ENTRY-RESET. FIRST executable
        # statement of determine_mode. Clears any prior tick's off_peak
        # drain-branch stamp so DP consumers see a fresh value only if
        # THIS tick's off_peak drain-fallback branch re-stamps it (see
        # end of the off_peak branch below). determine_mode has NO await
        # in its body, so this reset is synchronous-airtight across all
        # early-return paths — closes the D2-HIGH-1 inter-tick refill.
        self._offpeak_drain_branch_target = None
        # D-MED-1 ENTRY-RESET: the rung intent is per-tick. Early-return
        # paths (full_hold / peak / storm ...) never reach _gate_is_open, so
        # without this a prior tick's "redirect" would keep the EVs paused.
        self._arbitrage_intent = None
        # EV-ARBITRAGE-RUNG1-WAIT-OSCILLATION-1 D3 ENTRY-RESET: display
        # stamp is per-tick; set only where rung-1 entry is evaluated.
        self._arb_last_redirectable_kw = None
        # EC-DEGRADED-DATA-POLICY-1 R2-7 ENTRY-RESET: the D3 withhold flag
        # is per-tick. The fully-blind branch returns without `_result`, so
        # without this a prior tick's True would stick on the sensor.
        self._grid_charge_withheld_untrusted = False
        self._grid_charge_withhold_dispatch_failed = False
        # EC storm/blind Stage A D-A2 ENTRY-RESET: the registered reserve
        # floor is per-tick. Assigned ONLY right after each
        # `_inclement_decision` call below (sighted + fully blind); every
        # early return before those (grid disconnect) leaves it None.
        self._tick_reserve_floor = None
        # EC storm Stage B ENTRY-RESET: grid-buy stamp is per-tick, as is
        # the pre-onset latch ID engaged THIS tick (D-LOW-1 rollback key).
        self._tick_grid_buy = None
        self._tick_preonset_engaged_id = None
        # EC strategy revision b1 R1 ENTRY-RESET: the preserve floor the
        # WAIT floor and the drain fallback read is per-tick; set only in
        # the off_peak branch below (peak/mid_peak/storm never preserve).
        self._tick_r1_floor = None
        # EC strategy revision build 2 (R3b) ENTRY-RESET: export plan and
        # DTG desire are per-tick. Every early return (grid disconnect,
        # fully blind, storm, inclement holds) leaves them False → the
        # reconciler disarms (I-3 fail-safe = OFF).
        self._tick_export_planned = False
        self._tick_export_reason = "no_decision"
        self._tick_dtg_desired = (False, None, "no_decision")
        self._tick_export_grid_cap = None
        from homeassistant.util import dt as dt_util
        if now is None:
            now = dt_util.now()

        # arbitrage_solar_attainability_ladder D1: stash ev_load_w for
        # _gate_is_open / _classify_attain_rung to consult. EnergyCoordinator
        # passes the live EVChargerController.current_charging_load_w() per
        # tick; None means caller didn't compute it (older test paths) and
        # the classifier treats it as 0 (skip rung-1, conservative).
        self._tick_ev_load_w: float | None = ev_load_w

        # v4.5.0 D1: chunk lock reset on transition INTO off_peak.
        # `tou_transition_into` is the *new* period name — populated only
        # on the tick where TOU just changed. Other ticks pass None and
        # the lock state persists.
        if tou_transition_into == "off_peak":
            self.reset_arbitrage_chunk(reason="TOU transition INTO off_peak")

        soc = self.battery_soc
        # EC-DEGRADED-DATA-POLICY-1 — capture the resolver tier IMMEDIATELY
        # after the SOC read (before `current_storage_mode` / anything else
        # can touch the resolver). Generalises the v5.17.5 local
        # `soc_source_at_read`: every in-tick consumer (D3 withhold in
        # `_result`, D4 page, D5 attrs, the coordinator's D2a capture)
        # reads `self._tick_soc_source`, never re-derives the tier.
        self._tick_soc_source = self._soc_source_last
        soc_source_at_read = self._tick_soc_source
        current_mode = self.current_storage_mode
        envoy_avail = self.envoy_available
        # D4 — side effect only (page); runs once per determine_mode call on
        # BOTH the fully-blind return path and the proceeding path.
        self._evaluate_untrusted_boundary_page(now, tou_period)

        # ── v5.17.5 blind-hold gate relax (I-BH1) ─────────────────────────
        # Falsifiable invariant: "While telemetry-blind, URA must never
        # CONTINUE an active grid import into a higher-rate period; and
        # blind-hold may engage only when NO fresh SOC exists on ANY
        # resolver tier."
        #
        # Prior gate (`if not self.envoy_available:`) froze whatever state
        # was in place, including an ACTIVE mid_peak grid-import decision
        # from the D1b attain machinery, all the way into the peak boundary.
        # Live incident 2026-07-15: Envoy went telemetry-blind at 14:26;
        # attain had legitimately set reserve=80 + charge_from_grid=ON at
        # 15:06 (mid_peak catch-up); the 16:00 peak boundary hit while the
        # blind-hold guard held the import ACTIVE. Two facts made the
        # freeze unnecessary:
        #   (a) SOC was being served via the 3-tier resolver's cloud
        #       fallback (soc_source=cloud_fallback) the whole time — the
        #       `battery_soc` property (see :636-714) returns primary →
        #       LKG (≤5min) → cloud fallback in that order;
        #   (b) control writes go to the CLOUD leg under v5.16.1 H1 — a
        #       blind Envoy cannot block them (see `_result` :3803+).
        #
        # Relaxed gate: proceed with the normal decision path WHEN a
        # non-envoy SOC tier resolved. This is the risk center of the
        # change — every downstream consumer of solar_production /
        # net_power in the proceeding path was audited for None-safety:
        #   * `solar_production` / `net_power` / `battery_power` (props at
        #     :811, :816, :824) — appear only in `_result`'s and
        #     `get_status`'s output dicts (:4011, :4147); dict emission
        #     tolerates None natively.
        #   * `_effective_import_kw` (:1561) — returns None on `net_power_w
        #     is None`; caller `_grid_import_guard_triggered` (:1569) treats
        #     None as "no trip"; arbitrage entry (:3207) also None-safe
        #     (`if snap is not None`).
        #   * `_observed_net_charge_rate_per_hour` (:2171) — returns None on
        #     cold-boot / degenerate window; callers already `if rate is
        #     not None`.
        #   * `classify_solar_day` (:1140) — reads Solcast, independent of
        #     Envoy telemetry.
        #   * `current_storage_mode` (:915) — reads write leg (cloud under
        #     H1); returns None safely.
        #   * peak / mid_peak / off_peak branches (:3433, :3454, :3556) —
        #     all use `soc is not None` guards.
        # Verdict: no additional None-safety fixes required in the
        # proceeding path.
        #
        # When the gate DOES engage (fully blind: envoy down AND SOC None
        # on all tiers), the D2 de-escalation safety net below handles a
        # standing grid-import into peak.
        if not envoy_avail and soc is None:
            _LOGGER.warning(
                "Envoy unavailable (SOC=%s, mode=%s) — holding current state",
                soc, current_mode,
            )
            # v4.3.0 D1 cosmetic fix: keep in-memory _arbitrage_active in sync
            # with the returned dict so the sensor doesn't show "arbitrage_active=False"
            # while the in-memory state still says True. When envoy comes back the
            # next decision cycle will re-evaluate and re-set as needed.
            self._arbitrage_active = False
            self._arbitrage_phase = ARBITRAGE_PHASE_NA
            # v4.5.0.2 fix: also sync _last_reason. Pre-fix, this early-return
            # path mutated _arbitrage_phase + _arbitrage_active without touching
            # _last_reason, leaving the sensor's `reason` attribute holding a
            # stale CHARGE/HOLD message from a prior tick while phase/active
            # showed "n/a"/False. Looked like a self-contradicting state to the
            # user. Now: reason matches phase. Discovered live during v4.5.0
            # post-deploy validation when an Envoy blip co-occurred with the
            # battery breaker tripping.

            # ── EC storm/blind Stage A D-A3 — blind decisions ──────────
            # Keep deciding while blind ("why stop reasoning when you
            # clearly can?"): run the inclement decision (per-tick cache),
            # register its floor, and emit AT MOST ONE reserve action, all
            # through `_reserve_action` (fold + stamp + deadband). Never
            # calls `_result` (no select, no CFG turn_on, no
            # `_desired_stamped_at` refresh — v5.17.5 I-D3 kept). Precedence:
            #   1. de-escalation (top rate / transition into top rate, CFG
            #      on, not full_hold): turn_off + reserve_soc, folded;
            #   2. hold (a floor is registered): max(F, base), never lowers;
            #   3. release (no floor, a blind write raised the reserve):
            #      restore the captured pre-raise value.
            decision = self._inclement_decision(tou_period, now)
            self._tick_reserve_floor = self._registered_floor(decision)
            de_escalate_actions: list[dict[str, Any]] = []
            de_escalate_reason: str | None = None
            _floor = self._tick_reserve_floor
            # v5.17.5 full_hold exemption, freshness reduced to the
            # current-tick decision (it was computed just above).
            _inc_full_hold = decision.hold_depth == "full_hold"
            _top_edge = self._is_top_rate_edge(now, tou_period, tou_transition_into)
            _res_eid = self._get_entity(
                "reserve_soc_number", DEFAULT_RESERVE_SOC_ENTITY, role="write",
            )
            _wl = self._get_state_float(_res_eid) if _res_eid else None
            _desired = self._last_reserve_level_desired
            # Pre-write base: last stamped desire, else write-leg, else None.
            _base = _desired if _desired is not None else _wl
            # Q6 (BLIND_RESPECT_MANUAL_LOWER, ruled False): when True, a
            # write-leg value below the stamped desire that URA did not
            # dispatch ends blind reserve writes for this episode.
            if (
                BLIND_RESPECT_MANUAL_LOWER
                and _wl is not None
                and _desired is not None
                and _wl < _desired
                and self._last_reserve_level != _wl
            ):
                self._blind_operator_override = True
            _cfg_write_eid = self._get_entity(
                "charge_from_grid",
                DEFAULT_CHARGE_FROM_GRID_ENTITY,
                role="write",
            )
            _cfg_live = self._get_state_bool(_cfg_write_eid)
            _cfg_last_cmd = self._last_charge_from_grid_command
            _cfg_currently_on = _cfg_live is True or _cfg_last_cmd is True
            _rule: str | None = None
            _target: int | None = None
            _compare_to: float | None = None
            if _top_edge and not _inc_full_hold and _cfg_currently_on:
                _rule = "deescalate"
                _target = int(self.reserve_soc)
                if _cfg_write_eid:
                    de_escalate_actions.append({
                        "service": "switch.turn_off",
                        "target": _cfg_write_eid,
                        "data": {},
                    })
            elif _floor is not None:
                _rule = "hold"
                _target = _floor if _base is None else max(_floor, int(_base))
                # Unreadable write leg: deadband against the stamp so a
                # missing hardware value can't cause a write every tick.
                _compare_to = _desired if _wl is None else None
            elif self._blind_raised:
                _rule = "release"
                _target = (
                    self._blind_pre_raise
                    if self._blind_pre_raise is not None
                    else int(self.reserve_soc)
                )
            if _rule is not None and not self._blind_operator_override:
                # EC reserve oracle phase 2 N11: the blind path keeps the
                # pre-cycle cloud compare even when a witness is healthy.
                _folded, _act = self._reserve_action(
                    _target, compare_to=_compare_to, witness_reference=False,
                )
                if _act is not None:
                    de_escalate_actions.append(_act)
                if _rule == "release":
                    self._blind_raised = False
                    self._blind_pre_raise = None
                elif (
                    _rule == "deescalate"
                    and self._blind_raised
                    and self._blind_pre_raise is not None
                    and _folded is not None
                    and _folded <= self._blind_pre_raise
                ):
                    # Already restored by the de-escalation write.
                    self._blind_raised = False
                    self._blind_pre_raise = None
                elif (
                    not self._blind_raised
                    and _folded is not None
                    and (_base is None or _folded > _base)
                ):
                    # Release arming (any rule): this write raised the
                    # reserve above its pre-write base.
                    self._blind_raised = True
                    self._blind_pre_raise = (
                        int(_base) if _base is not None else None
                    )
            else:
                _folded = None
            if _rule == "deescalate":
                de_escalate_reason = (
                    "Blind de-escalation — never import through the top "
                    f"rate blind (reserve→{_folded}, charge_from_grid→off)"
                )
                _LOGGER.warning(
                    "Blind de-escalation ENGAGED: envoy down + SOC "
                    "unresolved + %s + charge_from_grid ON — emitting "
                    "turn_off + reserve=%s",
                    tou_transition_into if tou_transition_into else tou_period,
                    _folded,
                )
            elif _rule == "hold":
                de_escalate_reason = (
                    f"Blind hold — inclement {decision.hold_depth} floor "
                    f"{_floor} (reserve→{_folded})"
                )
            elif _rule == "release":
                de_escalate_reason = (
                    f"Blind release — no inclement floor (reserve→{_folded})"
                )
            reason = (
                de_escalate_reason
                if de_escalate_reason is not None
                else "Envoy unavailable — holding (no commands issued)"
            )
            self._last_reason = reason
            self._last_mode = current_mode or "unknown"
            return {
                "mode": current_mode or "unknown",
                "reason": reason,
                "actions": de_escalate_actions,
                "soc": soc,
                "solar_production": self.solar_production,
                "net_power": self.net_power,
                "battery_power": self.battery_power,
                "solar_day_class": self.classify_solar_day(),
                "tomorrow_solar_class": "unknown",
                "envoy_available": False,
                "season": season,
                "arbitrage_active": False,
                "arbitrage_enabled": self._arbitrage_enabled,
                "arbitrage_phase": ARBITRAGE_PHASE_NA,
                "target_day_class": "unknown",
                "reserve_soc": self.reserve_soc,
                "charge_from_grid": False,
            }

        # Envoy telemetry-blind but SOC resolved via fallback tier —
        # proceed with the normal decision path. The reason line at each
        # emission below is not the right place to inject the degraded-
        # telemetry suffix (there are many); instead we stamp a flag the
        # emission sites read at the end. Simpler: append the suffix to
        # `_last_reason` after we get a result. Handled via a post-hoc
        # wrap below.
        # EC storm/blind Stage A D-A3: blind-episode flags are RAM-only and
        # end with the episode (any tick that does not engage the gate).
        self._blind_raised = False
        self._blind_pre_raise = None
        self._blind_operator_override = False
        self._degraded_telemetry_source = None
        if not envoy_avail:
            self._degraded_telemetry_source = soc_source_at_read
            _LOGGER.info(
                "Envoy telemetry-blind but SOC resolved via %s=%.1f%% — "
                "proceeding with normal decision path (degraded telemetry)",
                soc_source_at_read, soc,
            )

        # ── v4.5.0 D5 precedence chain — DO NOT REORDER ───────────────
        # v5.17.5 B-HIGH-1 REVISION: the precedence chain no longer holds
        # the WHOLE tick on `not self.envoy_available`. Under the relaxed
        # gate (I-BH1), envoy-blind + SOC resolvable via LKG/cloud
        # fallback proceeds to the branches below with `envoy_available`
        # marked False in the return dict and a `(degraded telemetry:
        # <src>)` suffix on `reason`. Fresh grid-charge ENTRY (attain
        # INACTIVE→charging; off_peak arbitrage CHARGE from non-charging
        # cfg) is blocked at the entry sites via
        # `_degraded_entry_refused` + `_breaker_guard_fail_closed_on_blind`.
        # Already-latched charges may continue (releasing mid-charge
        # causes symmetric harm). The FULLY blind branch (envoy down AND
        # SOC None) still short-circuits and additionally emits the
        # peak-de-escalation two-action set when CFG is ON at the peak
        # boundary. Order still matters:
        #   1. envoy_unavailable AND soc None → hold + peak de-escalation
        #   2. grid_disconnected → BACKUP mode (wins over ANY inclement hold)
        #   3. inclement hold-depth ladder (supersedes the old binary
        #      storm branch):
        #        - full_hold  → BACKUP / pre-charging immediately, short-
        #          circuiting the TOU branches (the slot the old binary
        #          storm hold used). Grid-disconnect still wins above it.
        #        - partial_hold → falls THROUGH to the TOU branches, but
        #          with an elevated effective_reserve floor =
        #          max(self.reserve_soc, decision.reserve_floor). Discharge
        #          proceeds but stops earlier (more backup retained).
        #        - allow_discharge → effective_reserve == self.reserve_soc,
        #          so the TOU branches behave byte-identically to a clear
        #          tick (regression guard).
        #   4. peak / mid_peak   → existing discharge logic (now reading
        #      effective_reserve instead of self.reserve_soc)
        #   5. off_peak          → arbitrage phase OR drain-target fallback
        # Reordering silently breaks: "grid-disconnect wins over a full_hold"
        # / "full_hold short-circuits TOU exactly as the old storm path" /
        # "allow_discharge byte-identical to no-storm path".
        # NOTE: _apply_evse_battery_hold (energy.py:_apply_evse_battery_hold
        # ~2678) runs AFTER this returns and is max()-safe — it can only
        # RAISE the reserve floor, never lower a full_hold/partial_hold
        # floor (EV audit §2). Fix 1 (A-HIGH-1/B-HIGH-1): the overlay is
        # the SOLE per-tick writer of `_last_reserve_level` (effective
        # post-max) alongside the dispatch tap. `_result` writes only the
        # pre-overlay STRATEGY-DESIRED into `_last_reserve_level_desired`.
        # This prevents the ping-pong that caused the write-verify sweep
        # to never verify reserve during standing EVSE holds.
        # ──────────────────────────────────────────────────────────────

        # Grid disconnected — emergency backup
        if not self.grid_connected:
            return self._result(
                BATTERY_MODE_BACKUP,
                "Grid disconnected — backup mode",
                current_mode,
                season=season,
            )

        # Inclement-weather hold-depth ladder (supersedes the binary storm
        # branch). full_hold short-circuits here exactly as the old storm
        # path did; partial_hold/allow_discharge fall through with an
        # elevated/unchanged effective_reserve.
        decision = self._inclement_decision(tou_period, now)
        # EC storm/blind Stage A D-A2 — register the tick floor (sighted
        # call site). `_reserve_action` folds it into every reserve emit.
        self._tick_reserve_floor = self._registered_floor(decision)
        if decision.hold_depth == "full_hold":
            if (
                decision.grid_precharge
                and soc is not None
                and soc < DEFAULT_STORM_CHARGE_THRESHOLD
            ):
                # v5.17.6 D-HIGH-2 exempt-bounded: refuse the FRESH
                # precharge entry only when degraded telemetry is
                # unbounded (stale full_hold decision >30 min or SOC
                # fully blind). Bounded-degraded path (fresh decision
                # + resolvable SOC) proceeds with a safety-over-cost
                # suffix on the reason. I-BH2 exemption documented on
                # `_precharge_refused_on_blind`.
                _pref_refused, _await_reason = self._precharge_refused_on_blind(
                    decision, soc
                )
                if _pref_refused:
                    _reason = (
                        f"Inclement ({decision.reason}) — precharge "
                        f"refused ({_await_reason}) — holding via backup "
                        f"(SOC {soc}%)"
                        if _await_reason
                        else (
                            f"Inclement ({decision.reason}) — precharge "
                            f"refused (degraded telemetry) — holding via "
                            f"backup (SOC {soc}%)"
                        )
                    )
                    return self._result(
                        BATTERY_MODE_BACKUP,
                        _reason,
                        current_mode,
                        reserve_level=decision.reserve_floor,
                        season=season,
                    )
                # Allowed path — annotate degraded exemption when in
                # effect. Suppress the standard `_result` degraded
                # suffix for this single call so the reason line stays
                # readable; safety-over-cost suffix subsumes it.
                _dts_saved = getattr(self, "_degraded_telemetry_source", None)
                if _dts_saved is not None:
                    _reason = (
                        f"Inclement ({decision.reason}) — pre-charging "
                        f"(SOC {soc}%) (storm precharge — safety over "
                        f"cost, degraded telemetry)"
                    )
                    self._degraded_telemetry_source = None
                    try:
                        _res = self._result(
                            BATTERY_MODE_SELF_CONSUMPTION,
                            _reason,
                            current_mode,
                            charge_from_grid=True,
                            reserve_level=decision.reserve_floor,
                            season=season,
                            # D3 / Q2 (operator 2026-10-04: keep): storm
                            # precharge is exempt from the cloud withhold.
                            # Belt-and-braces: unreachable on the cloud tier
                            # (Review C L1).
                            cloud_withhold_exempt=True,
                        )
                    finally:
                        self._degraded_telemetry_source = _dts_saved
                    # Review B B-LOW-2: `_result` derived envoy_available
                    # from the cleared source; keep it truthful (same as
                    # the pre-onset site) for `_track_envoy_availability`.
                    _res["envoy_available"] = False
                    return self._stamp_grid_buy(_res, decision)
                return self._stamp_grid_buy(self._result(
                    BATTERY_MODE_SELF_CONSUMPTION,
                    f"Inclement ({decision.reason}) — pre-charging (SOC {soc}%)",
                    current_mode,
                    charge_from_grid=True,
                    reserve_level=decision.reserve_floor,
                    season=season,
                    # D3 / Q2: storm precharge exempt (see above).
                    cloud_withhold_exempt=True,
                ), decision)
            # Already charged enough (or precharge off) — hold via backup.
            return self._result(
                BATTERY_MODE_BACKUP,
                f"Inclement ({decision.reason}) — holding charge (SOC {soc}%)",
                current_mode,
                reserve_level=decision.reserve_floor,
                season=season,
            )
        # ── EC storm Stage B D-B6 — pre-onset pre-charge (the one new
        # `_result(charge_from_grid=True)` call site). Fusion decided the
        # INV-6(iii) eligibility (option, class, eligible product,
        # forecast-confirmed buy, bottom rate, SOC < floor, latch / solar).
        # Here: (1) yield to a running arbitrage CHARGE / attain charge
        # (latch kept); (2) the shared blind refusal (REUSE, unchanged);
        # (3) emit through `_result` and set the latch. Refused / skipped /
        # ineligible → fall through to the TOU branches (the fold keeps
        # every reserve write >= the registered prepare floor).
        # Stage E §4.3 row 1 / INV-9: the value is set AND the slot holding
        # `now` is in the frozen buy schedule (replaces the bottom-rate gate).
        from .inclement import preonset_slot as _preonset_slot
        if (
            getattr(decision, "preonset_precharge", False)
            and getattr(decision, "preonset_target", None) is not None
            and _preonset_slot(now) in (
                getattr(decision, "preonset_buy_hours", ()) or ()
            )
            and soc is not None
            and self._arbitrage_phase != ARBITRAGE_PHASE_CHARGE
            and self._attain_state != "charging"
        ):
            _pre_refused, _ = self._precharge_refused_on_blind(decision, soc)
            if not _pre_refused:
                _onset = (
                    dt_util.as_local(decision.preonset_start).strftime("%H:%M")
                    if decision.preonset_start is not None else "?"
                )
                _reason = (
                    f"Inclement pre-onset ({decision.preonset_event}, onset "
                    f"{_onset}) — pre-charging (SOC {soc}%)"
                )
                # A-HIGH-1: mirror the full-hold storm path. Under bounded-
                # degraded telemetry `_precharge_refused_on_blind` ALLOWED
                # the buy; clear the degraded source around `_result` so its
                # D-MED-1 ON-heal guard does not silently drop the turn_on
                # (restored in `finally`; the suffix names the exemption).
                _dts_saved = getattr(self, "_degraded_telemetry_source", None)
                if _dts_saved is not None:
                    _reason = (
                        f"{_reason} (pre-onset precharge — safety over cost, "
                        f"degraded telemetry: {_dts_saved})"
                    )
                    self._degraded_telemetry_source = None
                try:
                    _res = self._result(
                        BATTERY_MODE_SELF_CONSUMPTION,
                        _reason,
                        current_mode,
                        charge_from_grid=True,
                        reserve_level=decision.preonset_target,
                        season=season,
                        cloud_withhold_exempt=True,
                    )
                finally:
                    if _dts_saved is not None:
                        self._degraded_telemetry_source = _dts_saved
                if _dts_saved is not None:
                    # `_result` derives envoy_available from the (cleared)
                    # source; keep the decision truthful for the Envoy
                    # outage tracker (`_track_envoy_availability`).
                    _res["envoy_available"] = False
                # D-LOW-1: latch + stamp only when the turn_on is actually
                # commanded (EnergyCoordinator un-engages in observation
                # mode, where nothing is dispatched).
                if self._cfg_buy_commanded(_res):
                    if (
                        decision.preonset_alert_id
                        and self._preonset_precharge_latch.get(
                            decision.preonset_alert_id,
                        ) != "engaged"
                    ):
                        self._preonset_precharge_latch[
                            decision.preonset_alert_id
                        ] = "engaged"
                        self._tick_preonset_engaged_id = decision.preonset_alert_id
                    self._tick_grid_buy = self._grid_buy_stamp(
                        decision, preonset=True,
                    )
                return _res

        # partial_hold/allow_discharge: TOU branches read effective_reserve.
        # For allow_discharge, decision.reserve_floor == self.reserve_soc so
        # this is byte-identical to a clear tick.
        effective_reserve = max(self.reserve_soc, decision.reserve_floor)

        # EC strategy revision build 2 (R3b): THE export_planned_today
        # predicate + the DTG desire, captured once here (sighted path,
        # partial_hold / allow_discharge) and read verbatim by the fill seam
        # and EnergyCoordinator's reconciler. Never raises (False = OFF).
        try:
            self._tick_export_planned, self._tick_export_reason = (
                self._evaluate_export_plan(now, soc, decision)
            )
            self._tick_dtg_desired = self.dtg_desired(
                now, self._tick_export_planned, soc,
            )
            # REV 4 A: on an export day the cap bounds every GRID buy.
            if self._tick_export_planned:
                self._tick_export_grid_cap = self._export_grid_cap()
        except Exception:  # noqa: BLE001 — export is never load-bearing
            _LOGGER.warning("R3b export plan evaluation failed", exc_info=True)
            self._tick_export_planned = False
            self._tick_export_reason = "error"
            self._tick_dtg_desired = (False, None, "error")
            self._tick_export_grid_cap = None
        # Build 2 R2 shortfall trip-wire (sighted ticks, every period).
        self._buffer_need_shortfall_tick(now, soc)

        # Review B-L2 / A-L5: stamp the display target on EVERY sighted tick
        # (peak / mid_peak too), not only off_peak. Display-only here, so a
        # raise cannot take down the decision; the off_peak branch re-stamps
        # on the decision path below.
        if tou_period != "off_peak":
            try:
                self._stamp_effective_buffer_target(now, tou_period)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("buffer-target display stamp failed", exc_info=True)

        # Peak period — battery covers home load, solar exports
        # Strategy 3 from codicil: self_consumption + low reserve
        if tou_period == "peak":
            # R3b (B0 assumption DTG_LIMIT_GOVERNS_STOP): when reserve_soc
            # (not the schedule limit) stops a DTG export, raise the peak
            # reserve to the stop level while DTG is desired ON.
            from . import energy_const as _k_dtg
            if (
                not _k_dtg.DTG_LIMIT_GOVERNS_STOP
                and self._tick_dtg_desired[0]
                and self._tick_dtg_desired[1] is not None
            ):
                effective_reserve = max(
                    effective_reserve, int(self._tick_dtg_desired[1]),
                )
            if soc is not None and soc > effective_reserve:
                return self._result(
                    BATTERY_MODE_SELF_CONSUMPTION,
                    "Peak — battery covers load, solar exports",
                    current_mode,
                    reserve_level=effective_reserve,
                    season=season,
                )
            return self._result(
                BATTERY_MODE_SELF_CONSUMPTION,
                f"Peak but SOC low ({soc}%) — minimal discharge",
                current_mode,
                reserve_level=max(int(soc or 0) - 5, effective_reserve),
                season=season,
            )

        # Mid-peak strategy depends on season:
        # - Summer: hold battery for upcoming peak (mid-peak is a bridge)
        # - Shoulder/Winter: mid-peak IS the highest-rate period (no peak exists).
        #   Discharge battery to cover load; solar exports at $0.086/kWh.
        if tou_period == "mid_peak":
            # D1b — operator-mandated mid_peak attainability continuation
            # (covers PEAK when off_peak couldn't fill the buffer). State-
            # matrix invariant change: charging is now permitted in mid_peak
            # IFF (a) attain is latched OR entry predicate fires, (b)
            # mid_peak rate < peak rate, (c) soc < peak_buffer_target, and
            # (d) peak is still ahead. Charging during PEAK remains
            # structurally impossible (no attain branch in the peak path).
            # Operator: "arbitrage IS arbitrage... if we can't cover
            # mid_peak we absolutely need to cover peak."
            # EC strategy revision b1 (F2): the continuation compares with
            # the effective target of the mid_peak→peak window. Build 1
            # sizes winter pre-dawn windows only, so here (summer, peak
            # window) it equals the cap. Build 2 (R3b fill-to-100) must pin
            # this site to the NON-EXPORT target (REV 2 F3 / R1-H1).
            _mp_target = self.effective_peak_buffer_target(now, tou_period)
            if (
                self._arbitrage_enabled
                and _mp_target is not None
                and soc is not None
                and soc < _mp_target
                and season == "summer"
                and self._tou is not None
                and self._tou.peak_ahead_before_offpeak(now)
            ):
                tomorrow_class_mp = self.classify_tomorrow_solar()
                target_day_class_mp = self._classify_target_day(now)
                attain_result = self._run_attain_branch(
                    soc=soc,
                    now=now,
                    tou_period="mid_peak",
                    target_day_class=target_day_class_mp,
                    tomorrow_class=tomorrow_class_mp,
                    current_mode=current_mode,
                    season=season,
                    effective_reserve=effective_reserve,
                    hold_depth=decision.hold_depth,
                )
                if attain_result is not None:
                    return attain_result
            # Summer mid_peak is a *bracketed* period: pre-peak window (14-16)
            # then peak (16-20) then post-peak window (20-21). Holding for
            # peak is correct PRE-peak but wastes grid POST-peak (off_peak
            # at 21:00, tomorrow's solar refills). Gate the hold on a real-
            # time, season/midnight-safe lookahead. If no peak is ahead before
            # the next off_peak hour, fall through to the shoulder/winter
            # discharge branch below — same code path, no duplicated logic.
            # When no TOU engine is wired (legacy / non-arbitrage harnesses),
            # preserve the prior summer-always-hold behavior — we cannot
            # discriminate pre/post-peak without the engine.
            summer_peak_ahead = season == "summer" and (
                self._tou is None
                or self._tou.peak_ahead_before_offpeak(now)
            )
            if summer_peak_ahead:
                # Summer mid-peak, peak still ahead: hold charge for upcoming peak
                hold_reserve = int(soc) if soc is not None else 100
                # Bug Class #53: route through the inclement partial_hold floor
                # like every other reserve-emitting path this cycle. Byte-
                # identical when not partial_hold (helper guarantees this).
                hold_reserve = self._floor_reserve(
                    hold_reserve, effective_reserve, decision.hold_depth
                )
                return self._result(
                    BATTERY_MODE_SELF_CONSUMPTION,
                    "Mid-peak (summer) — holding charge for peak",
                    current_mode,
                    reserve_level=hold_reserve,
                    season=season,
                )
            # Shoulder/Winter mid-peak: discharge — this is the best rate window.
            # Summer post-peak mid_peak ALSO reaches here (no peak ahead before
            # off_peak) and shares the same discharge logic with a distinct reason.
            summer_post_peak = season == "summer" and not summer_peak_ahead
            if soc is not None and soc > effective_reserve:
                if summer_post_peak:
                    reason = (
                        "Mid-peak (summer, post-peak) — discharging, off_peak imminent"
                    )
                else:
                    reason = (
                        f"Mid-peak ({season}) — discharging, best rate window"
                    )
                return self._result(
                    BATTERY_MODE_SELF_CONSUMPTION,
                    reason,
                    current_mode,
                    reserve_level=effective_reserve,
                    season=season,
                )
            if summer_post_peak:
                reason = (
                    f"Mid-peak (summer, post-peak) but SOC low ({soc}%) — minimal discharge"
                )
            else:
                reason = (
                    f"Mid-peak ({season}) but SOC low ({soc}%) — minimal discharge"
                )
            return self._result(
                BATTERY_MODE_SELF_CONSUMPTION,
                reason,
                current_mode,
                reserve_level=max(int(soc or 0) - 5, effective_reserve),
                season=season,
            )

        # Off-peak — v4.5.0 D1 phased arbitrage path OR v4.3.4 drain-target path
        # Guard: only run off-peak logic for recognized off_peak period
        if tou_period != "off_peak":
            # Unrecognized period — treat as off-peak with conservative behavior
            _LOGGER.warning("Unexpected TOU period '%s' — treating as off-peak", tou_period)
        tomorrow_class = self.classify_tomorrow_solar()
        target_day_class = self._classify_target_day(now)

        # EC strategy revision b1 — ONE effective-target evaluation for the
        # off_peak target window (stamps the R2 diagnostics), then the R1
        # per-night preserve decision (captured once per tick; read by the
        # WAIT floor and the drain fallback below). determine_mode has no
        # await, so every site this tick sees the same inputs.
        _off_eff_target = self._stamp_effective_buffer_target(now, "off_peak")
        self._tick_r1_floor = self._decide_prepeak_preserve(
            soc, now, _off_eff_target, target_day_class,
        )

        # v5.17.1 D1 — Completed-chunk HOLD precedence (invariant I-AH1).
        # Live regression 2026-07-14: an 08:00 CHARGE brought SOC to
        # `peak_buffer_target` and set `_arbitrage_chunk_completed=True`;
        # by 09:31 the SOC had dipped 1% below target, `_classify_attain_rung`
        # returned rung_0 (projection ≥ entry_band with fresh solar),
        # `_gate_is_open` returned False, `_get_arbitrage_phase` returned
        # "n/a", and the drain-target fallback below emitted reserve=30 —
        # draining the purchased chunk hours before the boundary.
        #
        # Fix: when a chunk has already completed AND the target boundary
        # is still ahead, short-circuit to the arbitrage HOLD emission
        # BEFORE consulting the gate/rung ladder. HOLD's phase-rule 1
        # ("SOC ≥ target → HOLD") is otherwise unreachable when the rung
        # ladder closes the gate on a chunk that has already CHARGED to
        # target. The rung ladder remains authoritative for the
        # not-yet-charged path (`_arbitrage_chunk_completed=False`).
        #
        # Requires: arbitrage_enabled + peak_buffer_target set + boundary
        # AHEAD (mins > 0 from `_attain_target_boundary`). Preserves:
        #   - pre-window WAIT (chunk NOT completed → this predicate False,
        #     existing drain/WAIT path unchanged, byte-identical).
        #   - no CHARGE re-entry (chunk lock stands; charge_from_grid=False).
        #   - inclement `partial_hold` floor via `_floor_reserve` — may
        #     only RAISE reserve above target.
        # v5.17.1 fix-up (D-HIGH-1): close the seam where rung_2 re-opens
        # the gate (e.g. `_observed_net_charge_rate_per_hour() is None`,
        # cold-boot, or solar collapse), phase-2 WAIT of
        # `_get_arbitrage_decision` fires and emits `reserve_soc` :2064 —
        # draining the completed chunk. TWO short-circuits, each with
        # explicit ownership; both run BEFORE `_gate_is_open` so no
        # reachable off_peak path can fall into phase-2 WAIT with a
        # completed chunk + boundary ahead.
        #
        # Precedence (documented):
        #   1. Attain-state "holding" owner: routes to
        #      `_get_attainability_hold_decision` (phase="attain"). Preserves
        #      the v5.5.3 attain machinery's ownership; test authority is
        #      `test_attainability_branch.py`.
        #   2. Otherwise (attain inactive / charging / never-entered), the
        #      D1 completed-chunk owner: emits phase=HOLD via
        #      `_floor_reserve(peak_buffer_target, ...)`. Test authority is
        #      `test_arbitrage_completed_chunk_hold_precedence.py`.
        # Only ONE fires per tick (return-on-match); no contradiction.
        if (
            self._arbitrage_enabled
            and _off_eff_target is not None
            and self._arbitrage_chunk_completed
            and self._attain_state == "holding"
        ):
            _bnd_dt_a, _, _ = self._attain_target_boundary(now, "off_peak")
            _now_for_cmp = now
            if _bnd_dt_a is not None and getattr(_bnd_dt_a, "tzinfo", None) is not None:
                if getattr(_now_for_cmp, "tzinfo", None) is None:
                    try:
                        from homeassistant.util import dt as _dt_util
                        _now_for_cmp = _now_for_cmp.replace(tzinfo=_dt_util.UTC)
                    except Exception:  # noqa: BLE001
                        pass
            if _bnd_dt_a is not None and _bnd_dt_a > _now_for_cmp:
                return self._get_attainability_hold_decision(
                    soc=soc, now=now,
                    target_day_class=target_day_class,
                    tomorrow_class=tomorrow_class,
                    current_mode=current_mode, season=season,
                    effective_reserve=effective_reserve,
                    hold_depth=decision.hold_depth,
                )
        if (
            self._arbitrage_enabled
            and _off_eff_target is not None
            and self._arbitrage_chunk_completed
            and self._attain_state != "holding"
        ):
            _bnd_dt, _bnd_period, _bnd_mins = self._attain_target_boundary(
                now, "off_peak",
            )
            # A-MED-1 / C-HIGH-1 fix-up: gate on boundary datetime ahead
            # (`_bnd_dt > now`) — the prior `_bnd_mins > 0` check skipped
            # the final sub-minute before the boundary while period was
            # still off_peak, allowing one tick to emit drain reserve.
            _now_for_cmp = now
            if _bnd_dt is not None and getattr(_bnd_dt, "tzinfo", None) is not None:
                # Normalize `now` to tz-aware for the comparison.
                if getattr(_now_for_cmp, "tzinfo", None) is None:
                    try:
                        from homeassistant.util import dt as _dt_util
                        _now_for_cmp = _now_for_cmp.replace(tzinfo=_dt_util.UTC)
                    except Exception:  # noqa: BLE001
                        pass
            if _bnd_dt is not None and _bnd_dt > _now_for_cmp:
                self._arbitrage_active = True
                self._arbitrage_phase = ARBITRAGE_PHASE_HOLD
                floored = self._floor_reserve(
                    _off_eff_target,
                    effective_reserve,
                    decision.hold_depth,
                )
                suffix = (
                    " (partial_hold floor)"
                    if floored != _off_eff_target else ""
                )
                return self._result(
                    BATTERY_MODE_SELF_CONSUMPTION,
                    f"Arbitrage HOLD — completed chunk, boundary ahead "
                    f"(reserve locked at {floored}%; "
                    f"SOC {soc}%; target_day={target_day_class}){suffix}",
                    current_mode,
                    charge_from_grid=False,
                    reserve_level=floored,
                    season=season,
                    tomorrow_solar_class=tomorrow_class,
                    arbitrage_active=True,
                    arbitrage_phase=ARBITRAGE_PHASE_HOLD,
                    target_day_class=target_day_class,
                )

        # v4.5.0 D1: arbitrage path overrides drain-target path when the
        # gate is open (arbitrage_enabled AND target_day in poor/very_poor,
        # extended via D3 multi_day if enabled). The new path is a four-
        # phase state machine; the drain-target path below is byte-for-
        # byte v4.3.4 behavior preserved for the single-user fallback
        # case (per state matrix invariant #1).
        if self._gate_is_open(now, target_day_class):
            return self._get_arbitrage_decision(
                soc=soc,
                now=now,
                target_day_class=target_day_class,
                tomorrow_class=tomorrow_class,
                current_mode=current_mode,
                season=season,
                effective_reserve=effective_reserve,
                hold_depth=decision.hold_depth,
            )

        # ── Attainability branch (fix-up pass — latched, solar-informed) ────
        # Arbitrage forecast gate closed but solar may still fail to deliver
        # (EV ensure-on, HVAC pre-cool, pool filtration etc.). When projection
        # at boundary < peak_buffer_target, pull grid to catch up. v1
        # observe-only on EVs (no EVSE coupling).
        if self._arbitrage_enabled:
            attain_result = self._run_attain_branch(
                soc=soc,
                now=now,
                tou_period="off_peak",
                target_day_class=target_day_class,
                tomorrow_class=tomorrow_class,
                current_mode=current_mode,
                season=season,
                effective_reserve=effective_reserve,
                hold_depth=decision.hold_depth,
            )
            if attain_result is not None:
                return attain_result
            # else: fall through to drain-target fallback below.

        # ----- Drain-target fallback path (unchanged from v4.3.4) -----
        # Used when arbitrage_enabled=False OR target_day_class ∉
        # (poor, very_poor). Per state matrix invariants 1 + 2.
        # v4.5.0 also clears the in-memory arbitrage flag so HOLD residue
        # doesn't carry over after the gate closes.
        self._arbitrage_active = False
        # Bug Class #55 (v5.17.2): when the arbitrage_solar_attainability
        # ladder benignly closed the gate (rung_0 solar-attain or rung_1
        # EV-redirect), surface a truthful phase + reason suffix instead
        # of the misleading "n/a". Display-layer only — actions and
        # reserve emission below are byte-identical.
        _ladder_phase: str | None = None
        _ladder_suffix: str = ""
        _gate_outcome = self._arb_last_gate_outcome
        if _gate_outcome in ("closed_rung_0", "closed_rung_1"):
            _ladder_phase = ARBITRAGE_PHASE_SOLAR_ATTAIN
            _proj = self._arb_last_projection_rung0
            _target = _off_eff_target
            if _gate_outcome == "closed_rung_0":
                _ladder_suffix = (
                    f" (rung_0: solar projected to attain {_proj}% "
                    f">= target {_target}% by boundary — no grid charge needed)"
                )
            else:
                _proj1 = self._arb_last_projection_rung1
                _ladder_suffix = (
                    f" (rung_1: EV pause redirects solar; projected "
                    f"{_proj1}% >= target {_target}% by boundary — no grid "
                    f"charge needed)"
                )

        # DRAIN-TARGET-DAY-STALENESS-1 (D3): swap the drain-class
        # derivation onto the shared, peak-anchored helper. The numeric
        # `drain_target` is the SINGLE source-of-truth from
        # `_drain_target_for(now)` — do NOT open-code a second dict
        # lookup or a second multi-day max (Bug Class #53 closure).
        # `drain_class_for_target` is retained only for the log/reason
        # display strings below; it names the class of the target day
        # (peak-anchored), and is bumped to the D+1 class only when the
        # multi-day max legitimately flips (matches the display bump the
        # old open-code did). When arbitrage is ON we never reach this
        # branch — arbitrage path wins.
        d1_class, d1_offset = self._resolve_target_day(now)
        drain_class_for_target = d1_class
        drain_target = self._drain_target_for(now)
        if self._multi_day_horizon_enabled:
            try:
                d2_class = self.classify_solar_day_n(d1_offset + 1)
            except Exception:  # noqa: BLE001
                d2_class = d1_class
            if (
                self._get_offpeak_drain_target(d2_class)
                > self._get_offpeak_drain_target(d1_class)
            ):
                drain_class_for_target = d2_class
        # A-CRIT-1 — off_peak partial_hold floor enforcement. The off_peak
        # branch otherwise never reads effective_reserve (full_hold short-
        # circuits earlier; allow_discharge keeps effective_reserve ==
        # self.reserve_soc, so allow_discharge stays byte-identical). ONLY a
        # partial_hold clamps the drain target up to the elevated floor so a
        # watch-uncorroborated / condition-only overnight watch retains the
        # 50% reserve instead of draining to drain_target (commonly 20-30%).
        # EC storm/blind Stage A (Rev 3.1 H4): keyed on the REGISTERED tick
        # floor, not `hold_depth == "partial_hold"`. Byte-identical here:
        # full_hold returns before this branch, and for partial_hold
        # `_tick_reserve_floor == decision.reserve_floor == effective_reserve`
        # (fusion's partial floor is already max(reserve_soc, partial)).
        # EC-PREONSET-REASON-NARRATION-1: keep the solar-class target for
        # narration only, so a floor-raised target is not printed as if it
        # were the drain target. Decisions still use `drain_target`.
        _solar_drain_target = drain_target
        # EC strategy revision b1 R1: a grid refill is scheduled before the
        # window → do not drain energy it would replace (floor = the latched
        # max(drain floor, min(SOC, target))). Composes under max() with
        # the inclement floor below; stamped into the DP value below.
        _r1_floor = self._tick_r1_floor
        _r1_raised = _r1_floor is not None and _r1_floor > drain_target
        if _r1_raised:
            drain_target = int(_r1_floor)
        _base_drain_target = drain_target
        if self._tick_reserve_floor is not None:
            drain_target = max(drain_target, self._tick_reserve_floor)
        if drain_target > _base_drain_target:
            _target_phrase = (
                f"storm floor {drain_target}% (drain target "
                f"{_base_drain_target}%, {drain_class_for_target}; floor "
                f"holds reserve)"
            )
        elif _r1_raised:
            _target_phrase = (
                f"pre-peak preserve {drain_target}% (grid refill scheduled "
                f"before the window; drain target {_solar_drain_target}%, "
                f"{drain_class_for_target})"
            )
        else:
            _target_phrase = (
                f"target {drain_target}% (target {drain_class_for_target})"
            )

        # dp-drain-target-value-stamp — VALUE STAMP. Publish the fully
        # composed off_peak drain target (post multi-day-max, post
        # partial_hold clamp) so EnergyCoordinator's DP tick can consume
        # THIS tick's value verbatim without re-deriving from the static
        # `_ev_battery_drain_soc` knob. Entry-reset at determine_mode's
        # top ensures ticks that never reach this line leave a None
        # value → DP declines / releases. Stamp the local `drain_target`
        # (int), not `effective_reserve`.
        self._offpeak_drain_branch_target = int(drain_target)

        if soc is not None and soc > drain_target:
            # Above target — drain stored solar (free energy)
            return self._result(
                BATTERY_MODE_SELF_CONSUMPTION,
                # CF-1 (convergent A-MED-1 / B-MED-1 / D-HIGH-1): narrate the
                # class actually driving `drain_target` (target-day, with the
                # multi-day-max bump live), not calendar tomorrow. Makes the
                # previously-dead `drain_class_for_target` variable live and
                # matches the peak-anchored `_threshold_position`/`_next_action`
                # phrasing (`target=<class>`) — no more self-contradicting
                # "target 30% (tomorrow excellent)" strings on class-disagreement
                # days.
                f"Off-peak drain — SOC {soc}% > {_target_phrase}{_ladder_suffix}",
                current_mode,
                reserve_level=drain_target,
                season=season,
                tomorrow_solar_class=tomorrow_class,
                target_day_class=target_day_class,
                arbitrage_phase=_ladder_phase,
            )

        # At/below target — hold and import cheap grid
        hold_reserve = int(soc) if soc is not None else drain_target
        # EC strategy revision b1 R1: hold the LATCHED preserve floor, not
        # a per-tick follow-SOC value (no write ratchet; I-2 reserve >=
        # min(soc, target)).
        if _r1_raised:
            hold_reserve = max(hold_reserve, int(_r1_floor))
        # A-CRIT-1 — when a partial_hold is active and SOC is already below the
        # elevated floor, recover toward the floor via cheap off_peak grid
        # rather than reporting a sub-floor reserve.
        # EC storm/blind Stage A (Rev 3.1 H4): keyed on the registered floor.
        if self._tick_reserve_floor is not None:
            hold_reserve = max(hold_reserve, self._tick_reserve_floor)
        return self._result(
            BATTERY_MODE_SELF_CONSUMPTION,
            # CF-1: same narration fix as the drain leg above.
            f"Off-peak hold — SOC {soc}% <= {_target_phrase}{_ladder_suffix}",
            current_mode,
            reserve_level=hold_reserve,
            season=season,
            tomorrow_solar_class=tomorrow_class,
            target_day_class=target_day_class,
            arbitrage_phase=_ladder_phase,
        )

    @staticmethod
    def _registered_floor(decision: Any) -> int | None:
        """EC storm/blind Stage A D-A2: the tick floor to register.

        ``decision.reserve_floor`` while holding (partial: max(reserve_soc,
        partial_floor); full sighted: int(soc), may be below reserve_soc;
        full blind: max(reserve_soc, partial_floor, blind slider)), else None.
        """
        depth = getattr(decision, "hold_depth", None)
        pre = getattr(decision, "preonset_floor", None)
        if depth == "full_hold":
            return int(decision.reserve_floor)
        if depth == "partial_hold":
            # EC storm Stage B D-B6: max(hold floor, prepare floor).
            if pre is not None:
                return max(int(decision.reserve_floor), int(pre))
            return int(decision.reserve_floor)
        # allow_discharge: the D-B6 prepare floor (None when none).
        return int(pre) if pre is not None else None

    def _is_top_rate_edge(
        self,
        now: datetime,
        tou_period: str,
        tou_transition_into: str | None,
    ) -> bool:
        """D-A3 de-escalation trigger: now is top rate, or this tick is the
        transition INTO the top-rate period (INV-4, rate rank not name).

        Engine absent → the legacy period-name literal (byte-safe).
        """
        tou = getattr(self, "_tou", None)
        if tou is None or not hasattr(tou, "is_top_rate"):
            return tou_period == "peak" or tou_transition_into == "peak"
        try:
            if tou.is_top_rate(now):
                return True
            return bool(
                tou_transition_into is not None
                and tou.is_top_period(tou.get_season(now), tou_transition_into)
            )
        except Exception:  # noqa: BLE001
            return tou_period == "peak" or tou_transition_into == "peak"

    def _tou_top_rate_attr(self) -> bool | None:
        """D-A1 display attr `tou_top_rate` (None without a TOU engine)."""
        tou = getattr(self, "_tou", None)
        if tou is None or not hasattr(tou, "is_top_rate"):
            return None
        try:
            from homeassistant.util import dt as dt_util
            return bool(tou.is_top_rate(dt_util.now()))
        except Exception:  # noqa: BLE001
            return None

    def _reserve_action(
        self,
        reserve_level: int | None,
        *,
        compare_to: float | None = None,
        witness_reference: bool = True,
    ) -> tuple[int | None, dict[str, Any] | None]:
        """EC storm/blind Stage A D-A2 — the ONE decision-side reserve writer.

        Returns ``(folded_target, action)``. Order is load-bearing:
          1. FOLD: ``max(reserve_level, self._tick_reserve_floor)`` when a
             floor is registered this tick (raise-only); ``reserve_level``
             otherwise. ``reserve_level`` None → ``(None, None)``: no
             reserve intent, no stamp.
          2. CLAMP 0–100.
          3. STAMP ``_last_reserve_level_desired`` from the folded, clamped
             value — BEFORE the stand-down/deadband decision, whether or not
             an action is emitted. This is the ONLY writer of that attribute
             in the package (INV-1(ii)); the EVSE overlay and
             ``force_redispatch`` compose from it, so they inherit the floor.
          4. STAND-DOWN skip, then the ≥2 DEADBAND against ``compare_to``
             when given (blind hold with an unreadable write leg), else the
             live write-leg state (pre-Stage-A `_result` behavior).

        Sighted ticks are byte-identical to the pre-Stage-A `_result` reserve
        block (golden `test_ec_stage_a_noop_golden.py`).
        """
        if reserve_level is None:
            return None, None
        _floor = getattr(self, "_tick_reserve_floor", None)
        folded = (
            max(reserve_level, _floor) if _floor is not None else reserve_level
        )
        target_reserve = max(0, min(100, folded))
        _folded_int = int(target_reserve)
        self._last_reserve_level_desired = _folded_int
        # EC-HOUSE-ENTITY-DEFAULTS-1 fix-up: resolve the write target
        # once; an unconfigured reserve role emits no write.
        _reserve_target = self._get_entity(
            "reserve_soc_number", DEFAULT_RESERVE_SOC_ENTITY,
            role="write",
        )
        current_reserve = (
            compare_to
            if compare_to is not None
            else self._get_state_float(_reserve_target)
        )
        # Root 2 (a) — HARD STAND-DOWN honesty. During a stand-down
        # on the reserve surface at `target_reserve` (== the stuck
        # non-compliant value), the normal 5-min dispatch tick MUST
        # NOT keep re-dispatching the same value. That would be
        # exactly the fight the stand-down was declared to prevent.
        # Any change in effective desire → target_reserve differs
        # from `_pending_standdown_value` → skip does not trigger →
        # the append proceeds normally = automatic resume. Reads via
        # the WriteVerifier public accessor so stand-down state
        # lives in one place.
        _wv = getattr(self, "_write_verifier", None)
        _standdown_skip = False
        if _wv is not None:
            try:
                from .energy_write_verify import (  # noqa: PLC0415
                    WRITE_VERIFY_SURFACE_RESERVE,
                )
                if _wv.is_standdown_active_for_value(
                    WRITE_VERIFY_SURFACE_RESERVE, target_reserve,
                ):
                    _standdown_skip = True
                    _LOGGER.debug(
                        "_reserve_action: reserve dispatch SKIPPED "
                        "(stand-down active for value=%d)",
                        target_reserve,
                    )
            except Exception:  # noqa: BLE001
                _standdown_skip = False
        if not _reserve_target or _standdown_skip:
            return _folded_int, None
        from . import energy_const as _ec  # noqa: PLC0415
        _db = float(_ec.RESERVE_DISPATCH_DEADBAND_PCT)
        _emit_value = target_reserve
        if compare_to is not None or not witness_reference:
            # `compare_to` (blind unreadable leg / attain no-witness) and the
            # blind de-escalation path (`witness_reference=False`, plan N11):
            # pre-cycle compare, unchanged (no trust rule, no gap, no nudge).
            _send = (
                current_reserve is None
                or abs(current_reserve - target_reserve) >= _db
            )
            # Fix-up LOW: name the reference these paths used.
            self._reserve_reference_source = (
                "compare_to" if compare_to is not None else "blind_cloud"
            )
        else:
            _send, _emit_value = self._reserve_reference_decision(
                target_reserve, current_reserve, _wv,
            )
        if _send:
            return _folded_int, {
                "service": "number.set_value",
                "target": _reserve_target,
                "data": {"value": _emit_value},
            }
        return _folded_int, None

    def _reserve_reference_decision(
        self, target: int, cloud: float | None, wv: Any,
    ) -> tuple[bool, int]:
        """EC reserve oracle phase 2 D1.3 — sighted send/skip decision.

        Returns ``(send, emitted_value)``. Order (first match wins, the
        stand-down skip has already run):
          C  no trusted witness → pre-cycle cloud compare (never gap-gated).
          T  trusted local → candidate iff |local - target| >= deadband
             (the cloud term is ignored: episode-B churn).
          L  landed request far from target (and not its nudge) → candidate;
             overrides T's within-deadband skip (R1-M1).
          G  a T/L candidate is suppressed while the same desire (target or
             its nudge) was dispatched within RESERVE_RESEND_MIN_GAP_S —
             never a raise (RG-H1), never a rule-C send.
        A surviving send picks its value through D2.
        """
        from homeassistant.util import dt as dt_util  # noqa: PLC0415
        from . import energy_const as _ec  # noqa: PLC0415
        db = float(_ec.RESERVE_DISPATCH_DEADBAND_PCT)
        nudge_t = _nudge_value(target)
        if wv is None:
            local, src = None, "no_verifier"
        else:
            try:
                soc = wv._read_soc_via_resolver(self)  # noqa: SLF001
                local, src = wv.trusted_local_reserve(self, target, soc)
            except Exception:  # noqa: BLE001
                local, src = None, "unavailable"
        last_ok = (
            self._reserve_last_ok_value
            if _ec.RESERVE_LEDGER_SEND_ENABLED else None
        )
        rule_l = (
            last_ok is not None
            and abs(last_ok - target) >= db
            and last_ok != nudge_t
        )
        if local is None:
            # Rule C (pre-cycle, byte-identical; INV-R3): plain target, no
            # gap, no nudge. (A D2 nudge here would change the emitted value
            # of a pre-cycle send — not one of INV-R3's two exceptions.)
            if cloud is None or abs(cloud - target) >= db:
                self._reserve_reference_source = (
                    "cloud_low_soc_guard" if src == "low_soc_guard" else "cloud"
                )
                return True, target
            if not rule_l:
                self._reserve_reference_source = (
                    "cloud_low_soc_guard" if src == "low_soc_guard" else "cloud"
                )
                return False, target
            source = "ledger"
            is_raise = target > last_ok
        else:
            rule_t = abs(local - target) >= db
            if not rule_t and not rule_l:
                self._reserve_reference_source = src
                return False, target
            source = src if rule_t else "ledger"
            is_raise = target >= local + db
        # Rule G (gates T/L only; never a raise).
        gap = float(_ec.RESERVE_RESEND_MIN_GAP_S)
        att_at = self._reserve_last_attempt_at
        if gap > 0 and att_at is not None and not is_raise:
            try:
                age = (dt_util.utcnow() - att_at).total_seconds()
            except Exception:  # noqa: BLE001
                age = None
            if (
                age is not None
                and age < gap
                and self._reserve_last_attempt_value in (target, nudge_t)
            ):
                self._reserve_reference_source = "in_flight"
                return False, target
        self._reserve_reference_source = source
        emit = _reserve_emit_value(self, target, cloud)
        if emit != target:
            # Fix-up D-MED-1: a raise (exempt from rule G, so it retries every
            # tick) nudges at most once per gap; otherwise the plain/nudge
            # alternation doubles the real writes of a stuck raise.
            _nat = self._reserve_last_nudge_at
            if is_raise and gap > 0 and _nat is not None:
                try:
                    _nage = (dt_util.utcnow() - _nat).total_seconds()
                except Exception:  # noqa: BLE001
                    _nage = None
                if _nage is not None and _nage < gap:
                    return True, target
            self._reserve_last_nudge_at = dt_util.utcnow()
            # Fix-up round 2 D2-LOW-1: the nudge URA itself applied, so the
            # verifier treats only THIS pair as one desire.
            self._reserve_last_nudge_pair = (int(target), int(emit))
        return True, emit

    def _result(
        self,
        mode: str,
        reason: str,
        current_mode: str | None,
        charge_from_grid: bool = False,
        reserve_level: int | None = None,
        season: str | None = None,
        tomorrow_solar_class: str | None = None,
        arbitrage_active: bool = False,
        arbitrage_phase: str | None = None,
        target_day_class: str | None = None,
        cloud_withhold_exempt: bool = False,
    ) -> dict[str, Any]:
        """Build battery decision result with actions.

        Uses reserve level as the primary control lever per Enphase codicil.
        Mode changes happen first, then reserve adjustment, then charge_from_grid.
        60-90s buffer built into decision cycle (5min interval) accommodates Enphase latency.

        EC-DEGRADED-DATA-POLICY-1 D3: ``cloud_withhold_exempt`` — passed
        True ONLY by the storm-precharge call sites (operator Q2).
        """
        # v5.17.5 I-BH1 — when the caller is proceeding on non-envoy SOC
        # (degraded telemetry), annotate the reason so the state is
        # visible on the strategy sensor. Set by `determine_mode` on the
        # relaxed-gate branch; cleared on entry there (implicit — attr
        # only exists while set). Safe if unset.
        _dts = getattr(self, "_degraded_telemetry_source", None)
        if _dts:
            reason = f"{reason} (degraded telemetry: {_dts})"
        # EC-DEGRADED-DATA-POLICY-1 D3 — CHOKEPOINT (I-3): cloud SOC is never
        # the sole basis for a grid charge. Every `charge_from_grid=True`
        # emitter reaches the decision dict through here. Reads the tier
        # captured at the top of THIS determine_mode call (never re-derived:
        # the `soc` key below re-reads `battery_soc`). Forcing False makes
        # the else-branch below emit `switch.turn_off` when the CFG reads on
        # (stand-down of a latched charge) AND changes the RETURNED key the
        # breaker chokepoint reads (R2-11). reserve_level is untouched.
        if (
            charge_from_grid
            and getattr(self, "_tick_soc_source", None) == "cloud_fallback"
            and not cloud_withhold_exempt
        ):
            charge_from_grid = False
            reason = f"{reason} (grid charge withheld: cloud-only battery reading)"
            self._grid_charge_withheld_untrusted = True
        # EC build 2 REV 4 A (operator option A): on an export day the fill
        # target is 100 for SOLAR, but a GRID buy stops at Max Pre-Peak Fill
        # (the cap). Per-tick value, entry-reset in determine_mode; None on
        # every non-export tick → byte-identical.
        _xcap = getattr(self, "_tick_export_grid_cap", None)
        if charge_from_grid and _xcap is not None:
            _soc_x = self.battery_soc
            # Fix-up D-LOW-2: stop one decision tick of max-rate charge
            # early so the next tick's stand-down cannot overshoot the cap.
            # Tick = the EC's configured decision interval (pushed by
            # EnergyCoordinator), else DEFAULT_DECISION_INTERVAL_MINUTES.
            from .energy_const import (
                BATTERY_MAX_CHARGE_KW as _MAXKW,
                DEFAULT_DECISION_INTERVAL_MINUTES as _TICKM,
            )
            _capk = self._battery_capacity_kwh() or float(BATTERY_CAPACITY_KWH)
            _tickm = getattr(self, "_decision_interval_min", None) or _TICKM
            _tick_pct = (
                float(_MAXKW) * float(_tickm) / 60.0 / float(_capk) * 100.0
                if _capk > 0 else 0.0
            )
            if _soc_x is not None and float(_soc_x) >= float(_xcap) - _tick_pct:
                charge_from_grid = False
                reason = (
                    f"{reason} (grid fill stops at the {_xcap}% cap; "
                    "solar fills to the export target)"
                )
        actions: list[dict[str, Any]] = []

        # H1 (2026-07-13): all three surfaces use role="write" so the
        # cloud-first routing (default ON) points writes AND the
        # command-state PRE-READS below at the same leg (W-5 coherence).
        # storage_mode additionally needs local→cloud LABEL mapping
        # when the write target is the cloud select.
        from .energy_const import STORAGE_MODE_LOCAL_TO_CLOUD

        # 1. Storage mode — only change if different from current
        if current_mode is not None and mode != current_mode:
            sm_target = self._get_entity(
                "storage_mode", DEFAULT_STORAGE_MODE_ENTITY, role="write",
            )
            sm_cloud_target = self._cloud_write_target("storage_mode")
            if sm_target is not None and sm_target == sm_cloud_target:
                sm_option = STORAGE_MODE_LOCAL_TO_CLOUD.get(mode, mode)
            else:
                sm_option = mode
            # EC-HOUSE-ENTITY-DEFAULTS-1 fix-up: no target → no write.
            if sm_target:
                actions.append({
                    "service": "select.select_option",
                    "target": sm_target,
                    "data": {"option": sm_option},
                })

        # 2. Reserve level — primary control lever. EC storm/blind Stage A
        # D-A2: the reserve block lives in `_reserve_action` (fold the
        # registered tick floor → clamp → stamp desired → stand-down →
        # deadband). `_result` keeps only the action; the folded target is
        # stamped there, never here.
        _folded_reserve, _reserve_act = self._reserve_action(reserve_level)
        if _reserve_act is not None:
            actions.append(_reserve_act)
        # EC storm Stage B D-B6 narration only: a floor-only pre-onset tick
        # names the prepare floor (the folded target) on the branch reason.
        _inc = getattr(self, "_last_inclement_decision", None)
        if (
            self._tick_reserve_floor is not None
            and getattr(_inc, "preonset_floor", None) is not None
            and _folded_reserve is not None
            and not reason.startswith("Inclement pre-onset")
            # EC-PREONSET-REASON-NARRATION-1: the off-peak leg already
            # names the floor; don't state it twice.
            and "storm floor " not in reason
        ):
            reason = f"{reason} + pre-onset floor {_folded_reserve}"

        # 3. Charge from grid control
        if charge_from_grid:
            current_cfg = self._get_state_bool(
                self._get_entity(
                    "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                    role="write",
                )
            )
            # v5.17.5 fix-up 4 D-MED-1: while telemetry is degraded, DO
            # NOT re-dispatch turn_on to a physically-OFF switch. The
            # latched attain CHARGING continuation path (energy_battery.py
            # :_run_attain_branch → _get_attainability_decision → _result)
            # otherwise fires the ON-direction self-heal blind (no live
            # net-power reading to size the panel draw) — framing-D
            # repro L3. If hardware still reads ON we let the maintain
            # path continue (releasing mid-charge = symmetric harm);
            # otherwise defer to the sighted path or operator ownership.
            _dts = getattr(self, "_degraded_telemetry_source", None)
            if _dts is not None and current_cfg is not True:
                try:
                    logged = self.__dict__.setdefault(
                        "_on_heal_suppressed_logged", set()
                    )
                    if _dts not in logged:
                        _LOGGER.warning(
                            "CFG ON-heal SUPPRESSED while degraded "
                            "(soc_source=%s, current_cfg=%s) — refusing "
                            "to re-dispatch turn_on blind; sighted path "
                            "or operator will own restart",
                            _dts, current_cfg,
                        )
                        logged.add(_dts)
                except Exception:  # noqa: BLE001
                    pass
                current_cfg = True  # short-circuit the append below
            if current_cfg is not True:
                # H1 addendum (2026-07-13): self-heal INFO log. Detect
                # the case that made the live tripwire go quiet: local
                # leg reads ON (stale/lying), cloud leg reads OFF, URA's
                # intent = ON. Under cloud-first reads, we RE-DISPATCH
                # turn_on to the cloud leg; surface the divergence so
                # operators see the self-heal happen.
                try:
                    local_eid = self._get_entity(
                        "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                        role="read",
                    )
                    local_cfg = self._get_state_bool(local_eid)
                    cloud_eid = self._get_entity(
                        "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                        role="write",
                    )
                    if (
                        local_cfg is True
                        and current_cfg is False
                        and local_eid != cloud_eid
                    ):
                        _LOGGER.info(
                            "H1 self-heal: charge_from_grid intent=on, "
                            "cloud=%s reads OFF, local=%s reads ON — "
                            "re-dispatching turn_on to cloud leg",
                            cloud_eid, local_eid,
                        )
                except Exception:  # noqa: BLE001
                    pass
                _cfg_on_target = self._get_entity(
                    "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                    role="write",
                )
                # EC-HOUSE-ENTITY-DEFAULTS-1 fix-up: no target → no write.
                if _cfg_on_target:
                    actions.append({
                        "service": "switch.turn_on",
                        "target": _cfg_on_target,
                        "data": {},
                    })
        else:
            current_cfg = self._get_state_bool(
                self._get_entity(
                    "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                    role="write",
                )
            )
            if current_cfg is True:
                # Fix-up A-LOW-2 (2026-07-13): OFF-direction symmetry
                # with the ON-direction self-heal INFO. If local reads
                # OFF while cloud reads ON, surface the divergence so
                # the operator can see the OFF-side self-heal in the log.
                try:
                    local_eid = self._get_entity(
                        "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                        role="read",
                    )
                    local_cfg = self._get_state_bool(local_eid)
                    cloud_eid = self._get_entity(
                        "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                        role="write",
                    )
                    if (
                        local_cfg is False
                        and current_cfg is True
                        and local_eid != cloud_eid
                    ):
                        _LOGGER.info(
                            "H1 self-heal: charge_from_grid intent=off, "
                            "cloud=%s reads ON, local=%s reads OFF — "
                            "re-dispatching turn_off to cloud leg",
                            cloud_eid, local_eid,
                        )
                except Exception:  # noqa: BLE001
                    pass
                actions.append({
                    "service": "switch.turn_off",
                    "target": self._get_entity(
                        "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                        role="write",
                    ),
                    "data": {},
                })

        self._last_mode = mode
        self._last_reason = reason
        # Fix 1 (A-HIGH-1 = B-HIGH-1): the STRATEGY-DESIRED reserve is
        # stamped to `_last_reserve_level_desired` ONLY. The single-writer-
        # per-tick effective ledger `_last_reserve_level(+_at)` is written
        # by `_apply_evse_battery_hold` (post-max effective) and by the
        # dispatch tap (`_tap_write_verifier`, actual dispatched value).
        # Under a standing hold with deadband suppressing dispatch, this
        # split prevents the 20↔60 ping-pong that permanently invalidated
        # the write-verify supersession belt (energy_write_verify.py:269)
        # and sweep window guard (:395). See docstring on
        # `self._last_reserve_level_desired` (init).
        # EC storm/blind Stage A D-A2: `_last_reserve_level_desired` is
        # stamped ONLY by `_reserve_action` (folded value, before the
        # deadband), called above.
        # v5.17.2 — stamp DESIRED for the other two surfaces every tick
        # regardless of whether an action was appended. This is the SAME
        # "strategy intent" values `_result` uses when it consults the
        # live oracle above to decide whether to dispatch (lines above:
        # `if current_cfg is not True:` / `if mode != current_mode:`);
        # exposing them as `_last_*_desired` lets the reversion sweep
        # retire records whose commanded value the strategy no longer
        # wants (see WriteVerifier._sweep_surface / STATUS_STALE).
        self._last_charge_from_grid_desired = bool(charge_from_grid)
        if current_mode is not None:
            self._last_storage_mode_desired = mode
        # v5.17.5 D3 — stamp a shared monotonic timestamp EVERY time
        # `_result` writes the desired-* ledger. WriteVerifier's sweep
        # will refuse to classify a divergence as a GENUINE reversion
        # (and thereby drive a self-heal re-dispatch) when this stamp is
        # older than N decision intervals. Blind-hold branches that
        # RETURN before reaching `_result` will leave this stamp
        # unchanged → sweep sees a stale desire → stands down. This
        # closes the loop that fought the operator's manual de-escalation
        # at 18:31 on 2026-07-15. Does NOT need to persist across boot:
        # post-boot desire is legitimately unstamped until the first
        # sighted tick, so the sweep's own stand-down covers the boot
        # transient.
        from homeassistant.util import dt as dt_util
        self._desired_stamped_at = dt_util.utcnow()
        # v5.15.x fix-up A/B-HIGH-2 — commanded ledger stamping MOVED to
        # the dispatch tap in energy.py::_tap_write_verifier so:
        #   (a) EVSE-hold max() raise at energy.py:2663-2678 is captured
        #       in the ledger (was: stamped pre-hold desired value);
        #   (b) charge_from_grid/storage_mode ledgers only advance when
        #       an action was actually appended + dispatched (was:
        #       stamped every cycle even with no action → false reversion
        #       alerts).
        # Fix 1: `_last_reserve_level` is NO LONGER stamped here — the
        # overlay + dispatch tap are the sole writers.
        # v4.5.0 D1: keep self._arbitrage_phase synced with the dict.
        # Defaults to "n/a" for any non-arbitrage code path (peak/mid_peak/
        # storm/disconnect), matching state matrix invariants 4 + 6.
        phase = arbitrage_phase if arbitrage_phase is not None else ARBITRAGE_PHASE_NA
        if mode != BATTERY_MODE_BACKUP and arbitrage_phase is None:
            # Peak/mid_peak rows of the matrix: arbitrage doesn't apply.
            # Use DISCHARGE label for sensor clarity when the existing
            # peak/mid_peak branches discharge the battery.
            if season is not None and ("Peak" in (reason or "")
                                        or "mid_peak" in (reason or "").lower()
                                        or "Mid-peak" in (reason or "")):
                phase = ARBITRAGE_PHASE_DISCHARGE
        self._arbitrage_phase = phase

        return {
            "mode": mode,
            "reason": reason,
            "actions": actions,
            "soc": self.battery_soc,
            "solar_production": self.solar_production,
            "net_power": self.net_power,
            "solar_day_class": self.classify_solar_day(),
            "tomorrow_solar_class": tomorrow_solar_class,
            # v5.17.5 I-BH1: reflect ACTUAL envoy availability so downstream
            # consumers (sensor attrs, tests) can distinguish "proceeded on
            # fallback tier" from "envoy healthy". The degraded telemetry
            # suffix in `reason` remains the primary human-visible signal.
            "envoy_available": bool(
                getattr(self, "_degraded_telemetry_source", None) is None
            ),
            "season": season,
            "arbitrage_active": arbitrage_active,
            "arbitrage_enabled": self._arbitrage_enabled,
            "arbitrage_phase": phase,
            "target_day_class": target_day_class,
            # Fix-up B-CRIT-1/B-CRIT-2: explicit breaker-safety key. Any
            # decision that commands `charge_from_grid=True` (arbitrage
            # CHARGE, ATTAIN, future rungs) carries this flag so the
            # coordinator chokepoint can pause EVs BEFORE dispatching
            # the grid-charge command — regardless of phase label. This
            # is the single source of truth for "this tick will pull
            # ~20 kW from the grid into the battery".
            "charge_from_grid": bool(charge_from_grid),
        }

    def _display_buffer_target(self) -> int | None:
        """Display-only: the effective target the LAST decision tick acted
        on (stamped by `_stamp_effective_buffer_target`), else the cap
        (boot, before the first off_peak tick). Never re-derives, never
        raises."""
        if self._tick_effective_buffer_target is not None:
            return self._tick_effective_buffer_target
        return self._peak_buffer_target

    def _threshold_position(self, soc: float | None, now: datetime) -> str:
        """v4.3.0 D5 / v4.5.0 D1: narrate where SOC sits relative to thresholds.

        DRAIN-TARGET-DAY-STALENESS-1 (D3, H-1): drain narration routes
        through `_drain_target_for(now)` — the same shared helper the
        accessor and emitter use — so a live read of `threshold_position`
        never contradicts `current_offpeak_drain_target` on the same
        sensor. The target-day class is named (`target=<class>`), not
        `tomorrow=<class>`, to match the peak-anchored model.
        NOT phase-gated; narrates a drain value on every tick (pre-existing
        behavior, preserved by design — see INV-DTDS-3 M-3 scoping).
        """
        if soc is None:
            return "SOC unknown — Envoy not reporting"
        s = float(soc)
        if s <= self.reserve_soc:
            return (
                f"SOC={s:.0f}% at/below reserve_soc ({self.reserve_soc}%) — "
                f"safety floor reached, no further discharge"
            )
        _tgt = self._display_buffer_target()
        if self._arbitrage_enabled and _tgt is not None and s >= _tgt:
            return (
                f"SOC={s:.0f}% at/above peak_buffer_target "
                f"({_tgt}%) — buffer locked when arbitrage gate is open"
            )
        drain = self._drain_target_for(now)
        target_class = self._resolve_target_day(now)[0]
        if s <= drain:
            return (
                f"SOC={s:.0f}% at/below drain_target ({drain}%, target={target_class}) — "
                f"will hold at SOC during off-peak (when arbitrage gate closed)"
            )
        return (
            f"SOC={s:.0f}% above drain_target ({drain}%, target={target_class}) — "
            f"will drain to target during off-peak (when arbitrage gate closed)"
        )

    def _next_action_estimate(self, soc: float | None, now: datetime) -> str:
        """v4.3.0 D5 / v4.5.0 D1: short narration of expected next-cycle action.

        DRAIN-TARGET-DAY-STALENESS-1 (D3, H-1): drain fallback routes
        through `_drain_target_for(now)`; class name reflects the
        peak-anchored target day, not calendar tomorrow.
        """
        if soc is None:
            return "no estimate — Envoy unavailable"
        phase = self._arbitrage_phase
        _tgt = self._display_buffer_target()
        if phase == ARBITRAGE_PHASE_CHARGE:
            return (
                f"grid charging to peak_buffer_target ({_tgt}%)"
            )
        if phase == ARBITRAGE_PHASE_ATTAIN:
            return (
                f"attainability grid charging to peak_buffer_target "
                f"({_tgt}%) — projection-driven catch-up"
            )
        if phase == ARBITRAGE_PHASE_HOLD:
            return (
                f"holding buffer at {_tgt}% until next high-rate window"
            )
        if phase == ARBITRAGE_PHASE_WAIT:
            # EC poor-night plan D2 / review #2 F9: both WAIT strings name
            # the floor WAIT actually parks at (same helper as the emitter).
            # A-LOW-1: show the value the WAIT emitter actually writes — the
            # wait floor composed with the cached per-tick inclement
            # partial_hold floor via the same `_floor_reserve` the emitter
            # uses (effective_reserve = max(reserve_soc, reserve_floor), as
            # in determine_mode). No try/except, matching the fallback
            # branch's unguarded `_drain_target_for` (B-LOW: decided no).
            _wait_base = self._arbitrage_wait_floor(soc, now)
            _dec = self._last_inclement_decision
            if _dec is not None:
                _wait_floor = self._floor_reserve(
                    _wait_base,
                    max(self.reserve_soc, _dec.reserve_floor),
                    _dec.hold_depth,
                )
            else:
                _wait_floor = _wait_base
            _sfx = " (partial_hold floor)" if _wait_floor != _wait_base else ""
            if self._arbitrage_chunk_completed:
                return (
                    f"arbitrage chunk completed — holding {_wait_floor}% "
                    f"floor{_sfx}"
                )
            return (
                f"waiting for charge window, holding {_wait_floor}% floor"
                f"{_sfx} (lead_time={self._arbitrage_charge_lead_time_min}m)"
            )
        if phase == ARBITRAGE_PHASE_DISCHARGE:
            return "discharging during high-rate window"
        # Fallback (gate closed or n/a): drain-target narration
        drain = self._drain_target_for(now)
        target_class = self._resolve_target_day(now)[0]
        if float(soc) > drain:
            return f"drain to {drain}% during off-peak (target={target_class})"
        return "hold at current SOC"

    async def force_redispatch(self, surface: str) -> None:
        """v5.19.0 D2 — narrow re-dispatch entrypoint for the pending
        watchdog.

        Contract (Tier 3, ratified 2026-07-17):

        * Re-derives the LIVE strategy desire at fire time; NEVER replays
          a stale detection-time value (retry freshness constraint).
        * Requires `_desired_stamped_at` fresh (< 600s). Stale desire =
          blind = no commands (I-D3).
        * Dispatches ONE service call through the HA service bus using
          the SAME entity choke point (`_get_entity(..., role="write")`)
          the normal emission uses. Does NOT bypass the single-writer.
        * Stamps the commanded ledger (`_last_reserve_level`,
          `_last_reserve_level_at`) with the re-dispatched value.
          `_last_reserve_level_at` is advanced ONLY when the value
          differs from the prior ledger value (same-value retries do
          NOT anchor a new episode window — the pending watchdog's
          `commanded_at` anchor is unchanged so the current episode
          continues through the ladder). See the guard at step (5).
        * Persistence: RAM-only. A restart wipes the retry state; this
          is intentional (see planning doc §Non-goals — no new
          persistence).

        Surface support: `reserve_soc` today. Other surfaces intentionally
        no-op (would need `charge_from_grid` / `storage_mode` retry
        semantics designed; scope-limited per plan Non-goals).
        """
        if getattr(self, "_battery_configured", True) is False:
            # WIGTON-EVSE-EVIQO-1 Table B: no battery → no battery write.
            return
        from homeassistant.util import dt as dt_util
        from .energy_const import DEFAULT_RESERVE_SOC_ENTITY
        from .energy_write_verify import WRITE_VERIFY_SURFACE_RESERVE
        if surface != WRITE_VERIFY_SURFACE_RESERVE:
            _LOGGER.debug(
                "force_redispatch: surface %s not supported today", surface,
            )
            return
        # (1) freshness re-check — belt+suspenders vs the caller's own
        # check. A retry MUST NOT run while blind.
        _dsa = getattr(self, "_desired_stamped_at", None)
        if _dsa is None:
            _LOGGER.info(
                "force_redispatch(%s): desire never stamped — no-op "
                "(I-D3 blind)",
                surface,
            )
            return
        try:
            _age = (dt_util.utcnow() - _dsa).total_seconds()
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "force_redispatch: desire stamp compare failed", exc_info=True,
            )
            return
        if _age > 600:
            _LOGGER.info(
                "force_redispatch(%s): desire stale (age=%.0fs > 600s) "
                "— no-op (I-D3 blind)",
                surface, _age,
            )
            return
        # (2) re-derive LIVE desire at fire time. NEVER capture upstream.
        # Root 1 fix (D-HIGH-1) — use EFFECTIVE post-overlay desire when
        # the write-verifier is wired. `_last_reserve_level_desired` is
        # the PRE-overlay strategy value; during an active EVSE hold the
        # hardware needs the post-overlay max()-raised value (e.g. 61)
        # instead of the strategy pre-overlay (e.g. 15). Re-dispatching
        # the pre-overlay value would clobber the hold and drain the
        # battery into the car. Fall back to pre-overlay only when the
        # verifier is not yet wired (early boot / test).
        live_desire = None
        wv = getattr(self, "_write_verifier", None)
        if wv is not None:
            try:
                live_desire = wv._effective_reserve_desired(self)  # noqa: SLF001
            except Exception:  # noqa: BLE001
                live_desire = None
        if live_desire is None:
            live_desire = getattr(self, "_last_reserve_level_desired", None)
        if live_desire is None:
            _LOGGER.info(
                "force_redispatch(%s): no live desire — no-op", surface,
            )
            return
        try:
            live_desire = int(max(0, min(100, int(live_desire))))
        except (TypeError, ValueError):
            _LOGGER.debug(
                "force_redispatch: desire not coercible to int (%r)",
                live_desire,
            )
            return
        # (3) resolve the write target via the same choke point as
        # `_result`. role="write" respects the H1 cloud-first routing.
        target = self._get_entity(
            "reserve_soc_number", DEFAULT_RESERVE_SOC_ENTITY, role="write",
        )
        if not target:
            _LOGGER.debug(
                "force_redispatch(%s): no write target resolved", surface,
            )
            return
        # EC reserve oracle phase 2 D2 (R2-M2): same-value-drop bypass. The
        # chosen value feeds ALL FOUR sinks below (service value, failure
        # record, step-5 ledger stamp, both governor rows).
        _gsf = getattr(self, "_get_state_float", None)
        _desire_pre_nudge = live_desire
        live_desire = _reserve_emit_value(
            self, live_desire, _gsf(target) if _gsf is not None else None,
        )
        # (4) dispatch through the HA service bus. Best-effort — a raise
        # here MUST NOT crash the sweep.
        try:
            await self.hass.services.async_call(
                "number", "set_value",
                {"entity_id": target, "value": live_desire},
                blocking=True,
            )
            _LOGGER.info(
                "force_redispatch(%s): re-dispatched value=%d to %s",
                surface, live_desire, target,
            )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "force_redispatch(%s): service call failed", surface,
                exc_info=True,
            )
            # D-MED-3: a raised re-dispatch is recorded like any other
            # battery write failure (`dispatch_failed` + anomaly + NM).
            if wv is not None:
                try:
                    await wv.record_dispatch_failed(
                        surface, live_desire, "number.set_value",
                        type(exc).__name__,
                        getattr(exc, "translation_key", None),
                    )
                except Exception:  # noqa: BLE001
                    _LOGGER.debug(
                        "force_redispatch: failure record raised", exc_info=True,
                    )
            # EC-RESERVE-WRITE-GOVERNOR-1 (C3, FAILED): AFTER the failure
            # record, in its OWN guard (plan G-1). `_coord` and the method
            # are reached through getattr ONLY, so a bare test object / coord
            # stub is a silent no-op and nothing here can re-enter the
            # service-call `except` above.
            try:
                from .hvac_strategy import WriteStatus  # noqa: PLC0415 — stdlib-only
                _rec = getattr(
                    getattr(self, "_coord", None), "_record_reserve_dispatch", None,
                )
                if _rec is not None:
                    _rec(
                        # D5: `control_change_pending` is DEFERRED.
                        status=(
                            WriteStatus.DEFERRED
                            if getattr(exc, "translation_key", None)
                            == "control_change_pending"
                            else WriteStatus.FAILED
                        ),
                        path="redispatch",
                        target=target, value=live_desire,
                        reason="force_redispatch (pending watchdog retry)",
                    )
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "force_redispatch: reserve_write row failed (failed)",
                    exc_info=True,
                )
            return
        # (5) stamp commanded ledger with the re-dispatched value so the
        # sweep sees a fresh commanded_at anchor. Mirrors the stamping
        # in _tap_write_verifier (energy.py:5236-5245).
        try:
            _now = dt_util.utcnow()
            # Fix-up HIGH-2: the plain/nudge pair of one desire does not
            # re-anchor the episode (same-value retry contract).
            _keys_fn = getattr(
                getattr(self, "_coord", None), "_ledger_anchor_keys", None,
            )
            _keys = (
                _keys_fn() if _keys_fn is not None
                else (getattr(self, "_last_reserve_level_desired", None),
                      _desire_pre_nudge)
            )
            if ledger_anchor_moves(
                self, self._last_reserve_level, live_desire, _keys,
            ):
                self._last_reserve_level_at = _now
            self._last_reserve_level = live_desire
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "force_redispatch: ledger stamp failed", exc_info=True,
            )
        # (6) EC-RESERVE-WRITE-GOVERNOR-1 (C3, APPLIED): AFTER the
        # try/except AND after step 5's ledger stamp (plan G-1), in its OWN
        # guard; getattr-only reach, so a missing `_coord` can neither fake
        # a `dispatch_failed` nor skip the stamp. `WriteStatus` is the
        # imported hvac_strategy enum — never re-typed.
        try:
            from .hvac_strategy import WriteStatus  # noqa: PLC0415 — stdlib-only
            _rec = getattr(
                getattr(self, "_coord", None), "_record_reserve_dispatch", None,
            )
            if _rec is not None:
                _rec(
                    status=WriteStatus.APPLIED, path="redispatch",
                    target=target, value=live_desire,
                    reason="force_redispatch (pending watchdog retry)",
                )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "force_redispatch: reserve_write row failed (applied)",
                exc_info=True,
            )
        # Fix-up LOW (D5): a re-dispatch that did not raise closes the
        # surface's `control_change_pending` episode, like the timer path.
        _ok_hook = getattr(wv, "note_dispatch_succeeded", None)
        if _ok_hook is not None:
            try:
                await _ok_hook(surface)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("force_redispatch: ok hook failed", exc_info=True)

    def get_status(self) -> dict[str, Any]:
        """Return current battery strategy status for sensor.

        v4.3.0 D3: includes threshold_warning when ladder is violated, plus
        the raw threshold values (arbitrage_trigger/target, drain_targets).
        v4.3.0 D5: includes threshold_position + next_action_estimate strings.
        v4.5.0 D1/D6: phased state machine attributes (arbitrage_phase,
        arbitrage_chunk_completed, peak_buffer_target, target_day_class,
        next_high_rate_transition, charge_window_opens_at).
        """
        from .energy_const import validate_threshold_ladder
        from homeassistant.util import dt as dt_util
        _v = validate_threshold_ladder(
            self.reserve_soc,
            self._drain_targets,
            arbitrage_trigger=None,  # v4.5.0: trigger removed (forecast-class gate)
            peak_buffer_target=self._peak_buffer_target,
        )
        # EC-SOC-LADDER-XVALIDATE-1: validator now returns (code, message)
        # or None. Existing consumers just want the human-readable message.
        warning = _v[1] if _v is not None else None
        soc = self.battery_soc
        # v5.20.0 D2 — evaluate READ-side observability once per
        # `get_status` render (fix-up B-HIGH-1: this method is called by
        # the strategy sensor, hvac_predict, and diagnostics — possibly
        # multiple times per decision interval; dwell timers are
        # wall-clock-anchored against `now` so multi-render ticks do NOT
        # accelerate confirmation). `soc` above already ran the 3-tier
        # resolver AND stamped `_soc_source_last`. Snapshot the primary
        # Envoy value directly so it never depends on the resolver's
        # tier choice; divergence evaluator ADDITIONALLY gates on
        # `_soc_source_last == "envoy"` (tier-consistency). Fix-up
        # A-HIGH-2: pass ONE `now` to all three evaluators so every read
        # + age computation shares the same wall-clock snapshot.
        try:
            now_tick = dt_util.utcnow()
            primary_snapshot = self._get_state_float(
                self._get_entity("battery_soc")
            )
            self._evaluate_soc_resolution(primary_snapshot, now=now_tick)
            self._evaluate_soc_divergence(primary_snapshot, now=now_tick)
            self._evaluate_cloud_settings_lag(now=now_tick)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("D2 evaluate failed (swallowed)", exc_info=True)
        # EC-DEGRADED-DATA-POLICY-1 D1 — stream-vs-native trust (same
        # caller as `_evaluate_soc_resolution`; wall-clock spaced, R2-5).
        try:
            self._evaluate_stream_divergence(now=dt_util.utcnow())
        except Exception:  # noqa: BLE001
            _LOGGER.debug("D1 stream divergence failed (swallowed)", exc_info=True)
        tomorrow_class = self.classify_tomorrow_solar()
        now = dt_util.now()
        # ARBITRAGE-GATE-D2-OFFBYONE-1: capture offset so the displayed
        # d2_class matches the target-day the decision paths use.
        target_day_class, _target_day_offset = self._resolve_target_day(now)

        # v4.5.0 D6: timing attributes
        next_transition_iso: str | None = None
        next_transition_period: str | None = None
        charge_window_opens_at_iso: str | None = None
        if self._tou is not None:
            nxt = self._tou.get_next_high_rate_transition(now)
            if nxt is not None:
                target_dt, period = nxt
                next_transition_iso = target_dt.isoformat()
                next_transition_period = period
                opens = target_dt - timedelta(
                    minutes=self._arbitrage_charge_lead_time_min
                )
                charge_window_opens_at_iso = opens.isoformat()

        # v4.5.0 D6: forecast outlook for cross-day reasoning
        # ARBITRAGE-GATE-D2-OFFBYONE-1: derive from target offset (see above).
        d2_class = (
            self.classify_solar_day_n(_target_day_offset + 1)
            if self._multi_day_horizon_enabled
            else "unknown"
        )

        # LKG wave 1 D2 — solar envelope observability (upper bound only —
        # symmetric with the SOC envelope attrs added in v5.28.0). None
        # when live-present or LKG expired; the operator can distinguish
        # "live" from "envelope-bounded" from the tier value.
        # Fix-up A-MED-2: route through the coordinator passthrough when
        # available so the emitted attrs honor the operator-configured
        # nameplate (CONF_ENERGY_SOLAR_NAMEPLATE_W) — otherwise the attr
        # path calls the battery method with nameplate=None, always
        # falling back to 19400 W AND firing the "unwired" one-shot log
        # even when the field IS configured. Divergent from the decision
        # envelope (which the pool reads via the passthrough).
        _s_env = None
        try:
            _coord = getattr(self, "_coord", None)
            if _coord is not None and hasattr(
                _coord, "solar_production_w_envelope"
            ):
                _s_env = _coord.solar_production_w_envelope()
            else:
                _s_env = self.solar_production_w_envelope()
        except Exception:  # noqa: BLE001
            _s_env = None
        return {
            "mode": self._last_mode or self.current_storage_mode or "unknown",
            "reason": self._last_reason or "initializing",
            "soc": soc,
            "solar_production": self.solar_production,
            "solar_production_w_envelope_lower": (
                _s_env[0] if _s_env else None
            ),
            "solar_production_w_envelope_upper": (
                _s_env[1] if _s_env else None
            ),
            "solar_production_w_envelope_tier": (
                _s_env[2] if _s_env else None
            ),
            "net_power": self.net_power,
            "battery_power": self.battery_power,
            "grid_connected": self.grid_connected,
            "envoy_available": self.envoy_available,
            "solar_day_class": self.classify_solar_day(),
            "tomorrow_solar_class": tomorrow_class,
            "target_day_class": target_day_class,
            # Inclement-weather observability. storm_forecast kept for
            # back-compat (any external NM/automation consumers) but now
            # derived from the cached fused decision rather than re-running
            # a per-attribute-read detection. **kw merge below.
            "reserve_soc": self.reserve_soc,
            # EC storm/blind Stage A D-A1: is the active period the season's
            # top import rate (rank, not name)? None when no TOU engine.
            "tou_top_rate": self._tou_top_rate_attr(),
            **self._inclement_attrs(),
            "arbitrage_active": self._arbitrage_active,
            "arbitrage_enabled": self._arbitrage_enabled,
            # v4.5.0 D2: rename arbitrage_target → peak_buffer_target.
            # Both keys present during migration window for any user
            # automations that read the old name. D6/v4.6.0 removes the
            # alias.
            # EC strategy revision b1 (F2): `peak_buffer_target` = the
            # EFFECTIVE target the last decision tick acted on; the raw
            # operator cap is `peak_buffer_target_operator`.
            "arbitrage_target": self._display_buffer_target(),
            "peak_buffer_target": self._display_buffer_target(),
            "peak_buffer_target_operator": self.peak_buffer_target_operator,
            # REV 4 C attribute audit: `effective_peak_buffer_target` CUT
            # (duplicate of `peak_buffer_target`, which already shows the
            # effective value; no consumer outside tests).
            "window_forecast_source": self._buffer_need_source,
            "buffer_need_pct": self._buffer_need_value,
            "window_net_load_forecast_kwh": (
                self._window_net_forecast.get("kwh")
                if self._window_net_forecast else None
            ),
            "window_net_load_forecast_days": (
                self._window_net_forecast.get("days")
                if self._window_net_forecast else None
            ),
            "buffer_need_enabled": self._buffer_need_enabled,
            "buffer_need_margin": self._buffer_need_margin,
            # R2 fire check: evaluations that sized (source == need) for
            # tonight's pre-dawn window, and last night's closed summary.
            "buffer_need_sized_evaluations_tonight": (
                self._r2_night["sized"] if self._r2_night else 0
            ),
            "buffer_need_last_night": self._r2_last_night,
            # Build 2: R2 shortfall trip-wire + R3b export diagnostics.
            "buffer_need_last_shortfall": self._r2_last_shortfall,
            # REV 4 C: RTE setting / measurement live on the "Battery
            # Efficiency" Number and "Battery Efficiency Measured" sensor.
            "peak_export_planned": self._tick_export_planned,
            "peak_export_reason": self._tick_export_reason,
            "dtg_desired": self._tick_dtg_desired[0],
            "dtg_stop_level": self._tick_dtg_desired[1],
            "dtg_reason": self._tick_dtg_desired[2],
            "peak_export_zero_fire_days": getattr(self, "_export_zero_fire_streak", 0),
            "peak_export_zero_fire_reason": getattr(self, "_export_zero_fire_reason", None),
            # REV 4 C: `prepeak_preserve_enabled` CUT — R1 and R2 are one
            # switch ("Smart Battery Fill" = `buffer_need_enabled`).
            "prepeak_preserve_floor": (
                self._r1_latch.get("floor") if self._r1_latch else None
            ),
            "arbitrage_phase": self._arbitrage_phase,
            # Bug Class #55 (v5.17.2): arbitrage rung/intent/projection
            # observability. Answers "why did/didn't the gate open" without
            # re-running the classifier. Values are last-tick diagnostic
            # stamps written by `_gate_is_open` + `_classify_attain_rung`.
            "arbitrage_rung": self._arb_last_rung,
            "arbitrage_intent": self._arbitrage_intent,
            "arbitrage_gate": self._arb_last_gate_outcome,
            "arb_projection_rung0": self._arb_last_projection_rung0,
            "arb_projection_rung1": self._arb_last_projection_rung1,
            # EV-ARBITRAGE-RUNG1-WAIT-OSCILLATION-1 D3: EV kW the rung-1
            # entry credited (0.0 = grid-fed, no entry); None when the tick
            # did not evaluate rung-1 entry.
            "arb_rung1_redirectable_kw": self._arb_last_redirectable_kw,
            # Attainability observability (operator-requested): tri-state +
            # entry-projection internals (frozen at entry while latched).
            "attain_state": self._attain_state,
            "attain_projected_soc_at_boundary": self._attain_projected_soc,
            "attain_solar_term_pct": self._attain_solar_term_pct,
            # R7.1 (I-NE3): projection horizon (minutes) mirrored from the
            # same ProjectionResult that produced `attain_projected_...`.
            "attain_projection_horizon_min": self._attain_projection_horizon_min,
            "arbitrage_chunk_completed": self._arbitrage_chunk_completed,
            "arbitrage_charge_lead_time_min": self._arbitrage_charge_lead_time_min,
            # v4.5.0.2 grid-import guard surfaces.
            # v5.5.x cycle (expose+default-off): when DISABLED, report kW as
            # None so the sensor never implies an unenforced 12 kW limit.
            # `arbitrage_grid_import_guard_enabled` is the single source of
            # truth for whether the guard is active.
            "arbitrage_grid_import_guard_enabled": (
                self._arbitrage_grid_import_guard_enabled
            ),
            "arbitrage_grid_import_guard_kw": (
                self._arbitrage_grid_import_guard_kw_configured
                if self._arbitrage_grid_import_guard_enabled
                else None
            ),
            "arbitrage_guard_aborted_at": self._arbitrage_guard_aborted_at,
            "arbitrage_guard_aborted_kw": self._arbitrage_guard_aborted_kw,
            "next_high_rate_transition": next_transition_iso,
            "next_high_rate_transition_period": next_transition_period,
            "charge_window_opens_at": charge_window_opens_at_iso,
            "forecast_outlook": {
                "d1_class": tomorrow_class,
                "d1_kwh": self.solcast_tomorrow,
                "d2_class": d2_class,
                # Self-describing sibling: at target_offset==0, d2_class is
                # tomorrow (n=1) not day_3 (n=2). Additive display attr, no
                # consumer, no decision-path change.
                "d2_offset": _target_day_offset + 1,
                "d2_kwh": self.solcast_day_3,
                "horizon_enabled": self._multi_day_horizon_enabled,
            },
            # REV 4 C: the retired very_poor tier (= Poor) is not shown.
            "drain_targets": {
                k: v for k, v in self._drain_targets.items() if k != "very_poor"
            },
            # EC-SOC-LADDER-FULL-WIRING-1: what the strategy actually acts
            # on (== drain_targets on a valid ladder).
            "drain_targets_effective": {
                k: v for k, v in self._effective_drain_targets().items()
                if k != "very_poor"
            },
            # EV charge-start dead-band fix D5: expose tonight's applicable
            # drain target and the effective release floor threaded into
            # both EV and plug drain-release gates. `drain_targets` above
            # already surfaces the per-class map; these two answer "which
            # entry is tonight's" and "what SOC does the EV release at".
            # CF-9 (LOW B6): wrap the three new drain-target attrs in a
            # try/except so a classify_* raise inside `_drain_target_for`
            # / `_resolve_target_day` doesn't kill the whole strategy
            # sensor render. None-safe when the resolver blows up.
            "current_offpeak_drain_target": self._safe_current_offpeak_drain_target(now),
            # CF-7: surface which resolver leg produced the current
            # target class ("solcast_today" | "solcast_tomorrow" |
            # "previous_resolved" | "tomorrow_solcast_fallback" |
            # "tou_raised" | "tou_no_transition" | "tou_fallback" |
            # "solcast_day_N"). Read-only, non-decision, non-persisted.
            "target_day_source": getattr(self, "_last_target_day_source", None),
            "target_day_class_cached": getattr(self, "_last_resolved_target_class", None),
            # EV dead-band fix-up A-MED-1/A-LOW-2: honest label. This is the
            # floor the battery is ACTUALLY parking at (last commanded reserve,
            # captures inclement partial_hold + arbitrage/attain parks), not a
            # parallel `max(static_reserve, drain_target)` re-derivation.
            "current_park_floor": self.current_park_floor(),
            # Rider (2026-07-13): honest attr surface. Live-observed
            # dissonance — during peak the ledger-first `current_park_floor`
            # can fall back to the drain-target derivation (e.g. reads 30 =
            # planned tonight) while the actually-commanded cloud reserve is
            # 10. Two new attrs make this legible without changing behavior:
            #   `current_commanded_reserve` — read from the CLOUD reserve
            #     entity via `_get_entity(role="write")` (the same write
            #     leg the emitter uses). None-safe when unavailable.
            #     v5.16.1 rule holds: NEVER source display from the LOCAL
            #     Enpower reserve number (witness-only, currently divergent
            #     at 80). role="write" resolves to the cloud oracle when the
            #     failover flag is set (steady-state deployment); the local
            #     leg only appears if cloud is unset (already coherently
            #     demoted, W-5).
            #   `park_floor_source` — "commanded" iff `current_park_floor`
            #     took the ledger fast-path (`_last_reserve_level` was not
            #     None); "planned_fallback" iff it derived from the
            #     drain-target / static reserve fallback branch.
            # Consumers `compose_release_floor` and the EV release path are
            # UNCHANGED — this is attr-surface honesty only.
            "current_commanded_reserve": self._read_current_commanded_reserve(),
            "park_floor_source": (
                "commanded" if self._last_reserve_level is not None
                else "planned_fallback"
            ),
            "effective_release_floor": max(
                int(self.reserve_soc or 0),
                int(self.current_park_floor() or self.reserve_soc or 0),
            ),
            "threshold_warning": warning,
            "threshold_position": self._threshold_position(soc, now),
            "next_action_estimate": self._next_action_estimate(soc, now),
            # v5.15.x diagnostics
            "soc_source": self._soc_source_last,
            # EC reserve oracle phase 2 D1.3.
            "reserve_reference_source": self._reserve_reference_source,
            # Fix-up LOW (E05): landed-request stamp, readable.
            "reserve_last_landed": self._reserve_last_ok_value,
            "reserve_last_landed_at": (
                self._reserve_last_ok_at.isoformat()
                if self._reserve_last_ok_at is not None else None
            ),
            # EC-DEGRADED-DATA-POLICY-1 D5 (attributes only). Tier trust is
            # derived from the per-tick capture, NOT `_soc_source_last`
            # (R2-7: HVAC/DP reads of battery_soc re-stamp it).
            "soc_tier_trusted": soc_tier_trusted(self._tick_soc_source),
            "stream_trust": self.stream_trust_state(),
            **self.stream_trust_diag_attrs(),
            "grid_charge_withheld_untrusted": bool(
                self._grid_charge_withheld_untrusted
            ),
            "grid_charge_withhold_dispatch_failed": bool(
                getattr(self, "_grid_charge_withhold_dispatch_failed", False)
            ),
            "arb_release_refused": self._arb_release_refused_ids(),
            # v5.20.0 D2 — SOC read-side observability. Distinct
            # namespace from write-verify's command_trail.
            "soc_resolution": self._soc_resolution_attrs(),
            **(
                self._write_verifier.get_status_attrs()
                if self._write_verifier is not None
                else {}
            ),
        }
