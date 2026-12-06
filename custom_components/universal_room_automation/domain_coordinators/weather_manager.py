"""WeatherProviderManager — ranked-list weather provider with failover + apparent-temp.

v4.7.x Cycle A: Replaces single-provider weather reliance with a ranked-list
manager that supports failover, staleness detection, and divergence flagging.

Bug class prevention:
- #5 (startup race): lazily initialized; returns None until first healthy probe
- #10 (cross-restart): no in-memory-only state; health re-derived from entity states
- #17 (unbounded retry): failover is state-driven, not timer-driven
- #19 (untracked tasks): all service calls awaited inline in event handlers
- #21 (timezone naive/aware): all datetime ops via dt_util only
- #22 (enum mismatch): WeatherProviderHealth as StrEnum
- #38 (async_listen unsub): every async_track_state_change_event unsub captured
- #42 (lambda + async_create_task): callbacks are @callback-decorated bound methods
"""
from __future__ import annotations

import asyncio
import logging
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta
try:
    from enum import StrEnum
except ImportError:  # Python < 3.11
    from enum import Enum
    class StrEnum(str, Enum):  # type: ignore[no-redef]
        def __str__(self) -> str:  # pragma: no cover
            return self.value
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event

try:  # EC storm Stage C D-C1 timer. Guarded so a reduced helpers.event (a
    # test double exposing only the state-change tracker) keeps the WPM
    # importable; async_setup falls back to a lazy import.
    from homeassistant.helpers.event import async_track_time_interval
except ImportError:  # pragma: no cover — real HA always has it
    async_track_time_interval = None  # type: ignore[assignment]
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .energy_const import (
    CONF_ENERGY_WEATHER_ENTITY,
    CONF_ENERGY_WEATHER_FALLBACK_1,
    CONF_ENERGY_WEATHER_FALLBACK_2,
    CONF_WEATHER_STALENESS_MAX_HOURS,
    CONF_WEATHER_DIVERGENCE_THRESHOLD_F,
    DEFAULT_WEATHER_ENTITY,
    DEFAULT_WEATHER_STALENESS_MAX_HOURS,
    DEFAULT_WEATHER_DIVERGENCE_THRESHOLD_F,
    # v4.7.17.2: rolling-median mechanic constants
    DPM_ROLLING_WINDOW_DAYS,
    DPM_ROLLING_WINDOW_MAX_DAYS,
    DPM_ROLLING_WINDOW_MIN_DAYS,
    DPM_P25_MIN_DAYS,
    FORECAST_FETCH_TIMEOUT_S,
    FORECAST_REFRESH_MIN,
    FORECAST_STALE_MIN,
)
from .signals import SIGNAL_WEATHER_PROVIDER_CHANGED, SIGNAL_WEATHER_DIVERGENCE_DETECTED

_LOGGER = logging.getLogger(__name__)

# Attribute names to probe for apparent temperature (provider-specific)
_APPARENT_TEMP_ATTRS = ("apparent_temperature", "temperature_feels_like")
# Hourly precipitation amount → mm, keyed by the entity's lower-cased
# `precipitation_unit` (HA UnitOfPrecipitationDepth: mm / cm / in).
# Unknown unit → passed through unchanged (A-LOW-3).
_PRECIP_TO_MM = {
    "mm": 1.0, "cm": 10.0, "in": 25.4, "inch": 25.4, "inches": 25.4,
}


class WeatherProviderHealth(StrEnum):
    """Health states for a weather provider."""

    HEALTHY = "healthy"
    UNAVAILABLE = "unavailable"
    STALE = "stale"
    NO_FORECAST = "no_forecast"
    # Provider has forecast but no apparent-temp attribute; still usable with fallback
    APPARENT_UNAVAILABLE = "apparent_unavailable"


# Broadened storm condition set (D4). The legacy set used by the superseded
# has_storm_forecast() is preserved as a subset, so installs without an NWS
# alerts sensor see no regression.
_STORM_CONDITIONS = frozenset({
    "lightning", "lightning-rainy", "hail",
    "tornado", "hurricane", "exceptional",
    "pouring", "snowy-rainy",
})


@dataclass(frozen=True)
class StormConditionResult:
    """ConditionElector result — broadened local condition cross-check (D4)."""

    is_stormy: bool
    healthy_provider_count: int
    stormy_provider_count: int
    contributing_conditions: tuple[str, ...]
    mode_used: str  # any|majority|unanimous


@dataclass
class WeatherForecast:
    """Parsed forecast from a single provider."""

    raw_high: float | None
    raw_low: float | None
    apparent_high: float | None
    apparent_low: float | None
    provider_id: str
    # "high" | "fallback_raw" | "apparent_unavailable_fallback_raw" | "degraded_single"
    apparent_confidence: str
    divergence_f: float | None
    fetched_at: datetime = field(default_factory=dt_util.utcnow)


class WeatherProviderManager:
    """Ranked-list weather provider manager with failover and apparent-temp primitive.

    Singleton per integration entry, stored at hass.data[DOMAIN]["weather_manager"].

    Public API:
        async get_today_forecast() -> WeatherForecast | None
        current_apparent_temp() -> tuple[float | None, float]
        baseline_delta_for_zone(zone_id, preset) -> float | None
    """

    def __init__(self, hass: HomeAssistant, options: dict[str, Any]) -> None:
        """Initialize manager with current CM entry options.

        Does NOT set up state listeners — call async_setup() separately.
        """
        self.hass = hass
        self._options = dict(options)
        self._unsub_handles: list = []

        # Cached forecast — refreshed on each provider state-change event
        self._cached_forecast: WeatherForecast | None = None
        self._last_probe_at: datetime | None = None

        # Tracks which provider is currently "active"
        self._active_provider: str | None = None
        # Reason for last failover (for sensor attribute)
        self._failover_reason: str = ""
        # Per-provider health states (derived on state-change events)
        self._provider_health: dict[str, WeatherProviderHealth] = {}
        # Per-provider today-high values (used for divergence detection)
        self._provider_highs: dict[str, float] = {}
        # Divergence flag + transition tracking (WPM-C3: fire signal on enter only)
        self._divergence_f: float | None = None
        self._divergent: bool = False
        self._was_divergent: bool = False

        # WPM-C1: re-entrancy guard — serialises concurrent _refresh_all_providers calls
        self._refresh_lock: asyncio.Lock = asyncio.Lock()
        # WPM-C2: track tasks created by state-change handler (Bug #19)
        self._pending_refresh_tasks: set[asyncio.Task] = set()

        # v4.7.17.2: rolling 14-day median of forecast apparent_high.
        # In-memory list of (date_iso, value) tuples. Persisted via HA Store
        # under key 'ura_dpm_apparent_high_ring' (hydrated lazily in
        # async_setup; saved on every record). DPM's relative_delta semantic
        # (today vs rolling median) replaces the v4.7.16.4 indoor-target frame.
        # EC storm Stage C D-C1: hourly forecast rows per provider, refreshed
        # every FORECAST_REFRESH_MIN under the WPM-C1 lock. provider ->
        # {"fetched_at": utc datetime, "rows": {hour_utc: row dict}}.
        # A provider without hourly support simply has no entry.
        self._hourly: dict[str, dict[str, Any]] = {}
        self.hourly_fetched_at: datetime | None = None
        self.hourly_providers_ok: int = 0
        # Review B B-MED-1: in-flight provider-recovery hourly catch-up.
        self._hourly_catch_up_task: asyncio.Task | None = None
        self._apparent_high_ring: list[tuple[str, float]] = []
        self._apparent_high_store: Store = Store(
            hass, version=1, key="ura_dpm_apparent_high_ring"
        )

    # -------------------------------------------------------------------------
    # Lifecycle
    # -------------------------------------------------------------------------

    async def async_setup(self) -> None:
        """Register state-change listeners on all configured provider entities."""
        providers = self._build_provider_list()
        if not providers:
            _LOGGER.warning(
                "WeatherProviderManager: no weather providers configured; "
                "using legacy CONF_ENERGY_WEATHER_ENTITY fallback"
            )
            legacy = self._options.get(CONF_ENERGY_WEATHER_ENTITY, DEFAULT_WEATHER_ENTITY)
            if legacy:
                providers = [legacy]

        # v4.7.17.2 fix-up B-H1: hydrate the ring BEFORE registering
        # state-change listeners. If listener registration happened first,
        # a provider state-change scheduled by HA core could fire
        # _handle_provider_state_change, which schedules a tracked refresh
        # task. That task races the in-flight Store.async_load(): the
        # refresh appends today's entry to a not-yet-hydrated empty ring
        # and persists, then the hydrate completes and overwrites the
        # in-memory ring with the OLD pre-race contents — silently
        # discarding today's entry. Bug Class #45 (concurrent reload race)
        # variant. Doing hydrate first closes the window — listeners are
        # registered against a fully-initialized ring.
        await self._hydrate_rolling_window_from_store()

        for entity_id in providers:
            if not entity_id:
                continue
            # Bug #38: capture unsub handle
            unsub = async_track_state_change_event(
                self.hass,
                [entity_id],
                self._handle_provider_state_change,
            )
            self._unsub_handles.append(unsub)

        _LOGGER.info(
            "WeatherProviderManager: watching %d provider(s): %s",
            len(providers),
            providers,
        )

        # Do an immediate probe so sensors have data before the first state change
        await self._refresh_all_providers()

        # EC storm Stage C D-C1: hourly outlook timer (unsub captured, Bug
        # #38) + an immediate first refresh as a TRACKED task (off the boot
        # path; `never_fetched` until it lands).
        _track = async_track_time_interval
        if _track is None:
            from homeassistant.helpers.event import (
                async_track_time_interval as _tti_fallback,
            )
            _track = _tti_fallback
        self._unsub_handles.append(_track(
            self.hass, self._on_hourly_timer,
            timedelta(minutes=FORECAST_REFRESH_MIN),
        ))
        self._on_hourly_timer(None)

    async def async_teardown(self) -> None:
        """Cancel all state-change listeners and in-flight refresh tasks."""
        for unsub in self._unsub_handles:
            unsub()
        self._unsub_handles.clear()

        # WPM-C2: cancel any in-flight refresh tasks (Bug #19)
        if self._pending_refresh_tasks:
            tasks = list(self._pending_refresh_tasks)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self._pending_refresh_tasks.clear()

        _LOGGER.debug("WeatherProviderManager: listeners and tasks cancelled")

    # -------------------------------------------------------------------------
    # Public API
    # -------------------------------------------------------------------------

    async def get_today_forecast(self) -> WeatherForecast | None:
        """Return today's forecast from the active provider.

        Returns None until the first successful probe (Bug #5 — startup race).
        On divergence, returns median value with divergence_f populated.
        """
        # Probe freshly on each call so callers always get current state
        await self._refresh_all_providers()
        return self._cached_forecast

    def current_apparent_temp(self) -> tuple[float | None, float]:
        """Return (apparent_temp_value, age_seconds) from active provider state.

        Reads the weather entity's current state attributes directly — NOT the
        forecast response. Uses the same apparent-temp attribute probing order
        as the forecast path. Returns (None, 0.0) when unavailable.
        """
        active = self._active_provider
        if not active:
            return (None, 0.0)
        try:
            state = self.hass.states.get(active)
            if state is None or state.state in ("unavailable", "unknown"):
                return (None, 0.0)
            attrs = state.attributes
            apparent = _probe_apparent_temp_attrs(attrs)
            if apparent is None:
                # Fallback to raw temperature attribute
                apparent = attrs.get("temperature")
            now = dt_util.utcnow()
            age = (now - state.last_changed).total_seconds() if state.last_changed else 0.0
            return (apparent, age)
        except Exception:  # pragma: no cover
            _LOGGER.debug("WeatherProviderManager.current_apparent_temp: read failed", exc_info=True)
            return (None, 0.0)

    def baseline_delta_for_zone(self, zone_id: str, preset: str = "home") -> float | None:
        """Return (today's forecast_apparent_high − 14-day rolling median).

        v4.7.17.2 semantic change: the baseline is now the rolling 14-day
        median of forecast apparent_high (a self-tuning proxy for "what
        feels normal here"), NOT the operator's indoor cool_target. The
        operator framing memo rejected the indoor-target frame because
        it conflated "what I want indoors" with "what counts as a mild
        outdoor day."

        zone_id and preset args are retained for signature stability —
        the rolling median is house-wide (single location, single weather
        provider), so zone-level baselines no longer apply. Callers at
        sensor.py + energy.py do not need to change.

        Returns None when:
          - forecast is unavailable (provider unhealthy / startup race)
          - rolling window has < DPM_ROLLING_WINDOW_MIN_DAYS entries
            (just-deployed install; ring is filling)
        """
        forecast = self._cached_forecast
        if forecast is None or forecast.apparent_high is None:
            return None

        baseline_median = self._rolling_median_apparent_high()
        if baseline_median is None:
            return None
        return forecast.apparent_high - baseline_median

    # -------------------------------------------------------------------------
    # Internal helpers
    # -------------------------------------------------------------------------

    def _build_provider_list(self) -> list[str]:
        """Build ordered list of configured provider entity IDs (filtering empty)."""
        providers = []
        primary = self._options.get(CONF_ENERGY_WEATHER_ENTITY, "")
        fallback1 = self._options.get(CONF_ENERGY_WEATHER_FALLBACK_1, "")
        fallback2 = self._options.get(CONF_ENERGY_WEATHER_FALLBACK_2, "")
        for eid in (primary, fallback1, fallback2):
            if eid and eid not in providers:
                providers.append(eid)
        return providers

    def _staleness_max_hours(self) -> int:
        """Return configured staleness limit in hours."""
        return int(self._options.get(
            CONF_WEATHER_STALENESS_MAX_HOURS, DEFAULT_WEATHER_STALENESS_MAX_HOURS
        ))

    def _divergence_threshold_f(self) -> float:
        """Return configured divergence threshold in degrees F."""
        return float(self._options.get(
            CONF_WEATHER_DIVERGENCE_THRESHOLD_F, DEFAULT_WEATHER_DIVERGENCE_THRESHOLD_F
        ))

    @property
    def divergence_threshold_f(self) -> float:
        """Public accessor for the configured divergence threshold in degrees F."""
        return self._divergence_threshold_f()

    def priority_rank_for(self, entity_id: str) -> int | None:
        """Return 0-indexed rank of entity_id in the configured provider list.

        Returns 0 for primary, 1 for fallback_1, 2 for fallback_2.
        Returns None if entity_id is not in the configured provider list.
        """
        providers = self._build_provider_list()
        try:
            return providers.index(entity_id)
        except ValueError:
            return None

    def _check_provider_health(self, entity_id: str) -> WeatherProviderHealth:
        """Derive health status for a single provider from current HA state.

        Staleness is time since the provider last REPORTED (the most recent
        of ``last_reported`` (HA >= 2024.3), ``last_updated`` and
        ``last_changed``), NOT time since its condition string changed.
        ``last_changed`` alone moves only when the condition changes, so a
        provider steady on ``sunny`` for 6h was marked STALE while still
        reporting every 30 min (URA-WEATHER-PROVIDERS-ALL-STALE-1, 2026-12-06).
        """
        try:
            state = self.hass.states.get(entity_id)
            if state is None or state.state in ("unavailable", "unknown"):
                return WeatherProviderHealth.UNAVAILABLE

            # Staleness check — time since the provider last reported.
            stamps = [
                ts for ts in (
                    getattr(state, "last_reported", None),
                    getattr(state, "last_updated", None),
                    getattr(state, "last_changed", None),
                )
                if isinstance(ts, datetime)
            ]
            stamps = [
                ts if ts.tzinfo is not None else ts.replace(tzinfo=dt_util.UTC)
                for ts in stamps
            ]
            if stamps:
                last_seen = max(stamps)
                now = dt_util.utcnow()
                age_hours = (now - last_seen).total_seconds() / 3600
                if age_hours > self._staleness_max_hours():
                    return WeatherProviderHealth.STALE

            # Apparent-temp presence check (soft — still usable via fallback)
            attrs = state.attributes
            apparent = _probe_apparent_temp_attrs(attrs)
            if apparent is None:
                return WeatherProviderHealth.APPARENT_UNAVAILABLE

            return WeatherProviderHealth.HEALTHY
        except Exception:
            _LOGGER.debug("WeatherProviderManager._check_provider_health error", exc_info=True)
            return WeatherProviderHealth.UNAVAILABLE

    async def _fetch_provider_forecast(self, entity_id: str) -> dict[str, Any] | None:
        """Call weather.get_forecasts for today's daily forecast.

        Returns the first daily forecast dict or None on any error.
        Bug #19: called inline (awaited), no fire-and-forget.
        """
        try:
            # Stage E E3: bounded (runs under `_refresh_lock`).
            async with asyncio.timeout(FORECAST_FETCH_TIMEOUT_S):
                response = await self.hass.services.async_call(
                    "weather",
                    "get_forecasts",
                    {"entity_id": entity_id, "type": "daily"},
                    blocking=True,
                    return_response=True,
                )
            if not response:
                return None
            # Response shape: {entity_id: {"forecast": [...]}}
            forecasts = (response.get(entity_id) or {}).get("forecast", [])
            if not forecasts:
                return None
            return forecasts[0]
        except Exception:
            _LOGGER.debug(
                "WeatherProviderManager: weather.get_forecasts failed for %s",
                entity_id,
                exc_info=True,
            )
            return None

    async def _refresh_all_providers(self) -> None:
        """Re-derive health, fetch forecasts, elect active provider, check divergence.

        WPM-C1: guarded by _refresh_lock to prevent concurrent execution (e.g.
        3 providers updating in the same event-loop tick each firing a state-change
        callback). Each provider's forecast is fetched exactly once and cached in
        `_fetched_forecasts` — the active provider reuses that result rather than
        making a second service call.
        """
        async with self._refresh_lock:
            await self._refresh_all_providers_locked()

    async def _refresh_all_providers_locked(self) -> None:
        """Inner body of _refresh_all_providers, runs under _refresh_lock."""
        providers = self._build_provider_list()
        if not providers:
            legacy = self._options.get(CONF_ENERGY_WEATHER_ENTITY, DEFAULT_WEATHER_ENTITY)
            if legacy:
                providers = [legacy]

        previous_active = self._active_provider
        new_active: str | None = None
        provider_highs: dict[str, float] = {}
        provider_apparent_highs: dict[str, float] = {}
        health_map: dict[str, WeatherProviderHealth] = {}
        # WPM-C1: cache each provider's forecast so the active provider isn't re-fetched
        fetched_forecasts: dict[str, dict] = {}

        for eid in providers:
            if not eid:
                continue
            health = self._check_provider_health(eid)
            health_map[eid] = health

            is_usable = health in (
                WeatherProviderHealth.HEALTHY,
                WeatherProviderHealth.APPARENT_UNAVAILABLE,
            )
            if not is_usable:
                continue

            forecast_data = await self._fetch_provider_forecast(eid)
            if forecast_data is None:
                health_map[eid] = WeatherProviderHealth.NO_FORECAST
                continue

            # Cache result — reused below for the active provider (WPM-C1)
            fetched_forecasts[eid] = forecast_data

            raw_high = _parse_float(forecast_data.get("temperature"))
            apparent_high = _probe_apparent_temp_attrs(forecast_data)

            if raw_high is not None:
                provider_highs[eid] = raw_high
            if apparent_high is not None:
                provider_apparent_highs[eid] = apparent_high

            if new_active is None:
                new_active = eid

        self._provider_health = health_map
        self._provider_highs = provider_highs

        # Elect active provider
        self._active_provider = new_active

        # Compute divergence across healthy providers
        divergence_f, is_divergent = self._compute_divergence(provider_highs)
        self._divergence_f = divergence_f
        self._divergent = is_divergent

        # Build the cached forecast from the active provider's already-fetched data
        if new_active:
            # WPM-C1: reuse cached result — NO second service call
            forecast_data = fetched_forecasts.get(new_active)
            if forecast_data:
                raw_high = _parse_float(forecast_data.get("temperature"))
                raw_low = _parse_float(forecast_data.get("templow"))
                apparent_high = _probe_apparent_temp_attrs(forecast_data)
                apparent_low = None  # Most providers don't expose apparent_low

                if apparent_high is not None:
                    confidence = "high" if not is_divergent else "low_divergent"
                elif len(providers) == 1:
                    apparent_high = raw_high  # fallback to raw
                    confidence = "fallback_raw"
                else:
                    apparent_high = raw_high  # fallback to raw with flag
                    confidence = "apparent_unavailable_fallback_raw"

                # WPM-H3: divergence median uses apparent highs, falls back to raw
                if is_divergent and len(provider_apparent_highs) >= 2:
                    vals = sorted(provider_apparent_highs.values())
                    mid = len(vals) // 2
                    apparent_high = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
                    confidence = "low_divergent"
                elif is_divergent and len(provider_highs) >= 2:
                    # Fallback: not enough apparent values — use raw median
                    vals = sorted(provider_highs.values())
                    mid = len(vals) // 2
                    apparent_high = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
                    confidence = "low_divergent"

                self._cached_forecast = WeatherForecast(
                    raw_high=raw_high,
                    raw_low=raw_low,
                    apparent_high=apparent_high,
                    apparent_low=apparent_low,
                    provider_id=new_active,
                    apparent_confidence=confidence,
                    divergence_f=divergence_f,
                    fetched_at=dt_util.utcnow(),
                )
                # v4.7.17.2: record today's apparent_high into the rolling
                # window for DPM's relative_delta computation. Dedupe by
                # date inside _record_daily_apparent_high — same date called
                # twice in one day is a single ring entry.
                #
                # v4.7.17.2 fix-up A-H2: ring key uses UTC date, not local.
                # Semantic: one canonical reading per UTC day. WPM's other
                # datetimes (fetched_at, last_changed comparisons) are all
                # UTC; mixing local-date keys with UTC timestamps created a
                # DST/tz-boundary regression risk on the cycle's central
                # correctness anchor. NOTE: this is INTENTIONALLY different
                # from the DPM winter gate's dt_util.now() — winter is a
                # calendar/operator-facing concept, this ring key is a
                # canonical-day concept.
                if apparent_high is not None:
                    await self._record_daily_apparent_high(
                        dt_util.utcnow().date().isoformat(), float(apparent_high),
                    )
            else:
                self._cached_forecast = None
        else:
            self._cached_forecast = None

        # Log failover if active provider changed
        if new_active != previous_active:
            if new_active is None:
                reason = "all_stale_or_unavailable"
                self._failover_reason = reason
                _LOGGER.info(
                    "WeatherProviderManager: all providers stale/unavailable "
                    "(checked %d providers)",
                    len(providers),
                )
            else:
                reason = f"previous={previous_active or 'none'}"
                self._failover_reason = reason
                _LOGGER.info(
                    "WeatherProviderManager: active provider -> %s (reason: %s)",
                    new_active,
                    reason,
                )
            # Fire dispatcher signal (Bug #38 — listeners on this signal clean up
            # via their own unsub chains)
            try:
                from homeassistant.helpers.dispatcher import async_dispatcher_send
                from .signals import SIGNAL_WEATHER_PROVIDER_CHANGED
                async_dispatcher_send(
                    self.hass,
                    SIGNAL_WEATHER_PROVIDER_CHANGED,
                    {"active": new_active, "reason": reason},
                )
            except Exception:
                _LOGGER.debug("WeatherProviderManager: dispatcher send failed", exc_info=True)

        # WPM-C3: fire divergence signal only on enter-divergence transition
        was_divergent = self._was_divergent
        self._was_divergent = is_divergent
        if is_divergent and not was_divergent:
            _LOGGER.warning(
                "WeatherProviderManager: divergence entered — %.1f°F exceeds threshold %.1f°F "
                "(providers: %s)",
                divergence_f or 0.0,
                self._divergence_threshold_f(),
                dict(provider_highs),
            )
            try:
                from homeassistant.helpers.dispatcher import async_dispatcher_send
                from .signals import SIGNAL_WEATHER_DIVERGENCE_DETECTED
                async_dispatcher_send(
                    self.hass,
                    SIGNAL_WEATHER_DIVERGENCE_DETECTED,
                    {"divergence_f": divergence_f, "provider_highs": dict(provider_highs)},
                )
            except Exception:
                _LOGGER.debug("WeatherProviderManager: divergence dispatcher send failed", exc_info=True)
        elif was_divergent and not is_divergent:
            _LOGGER.info(
                "WeatherProviderManager: divergence cleared (providers now within %.1f°F threshold)",
                self._divergence_threshold_f(),
            )

    def _compute_divergence(
        self, provider_highs: dict[str, float]
    ) -> tuple[float | None, bool]:
        """Compute divergence across ≥2 providers.

        Returns (divergence_f, is_divergent).
        """
        if len(provider_highs) < 2:
            return (None, False)
        vals = list(provider_highs.values())
        delta = max(vals) - min(vals)
        threshold = self._divergence_threshold_f()
        return (delta, delta >= threshold)

    # -------------------------------------------------------------------------
    # v4.7.17.2: Rolling 14-day median of forecast apparent_high
    #
    # Replaces the v4.7.16.4 _get_zone_baseline_high path. The rolling
    # median is a self-tuning proxy for "what feels normal here" — no
    # operator config required, naturally adapts to seasonal transitions
    # and climate shift. Persisted across HA restarts via HA Store under
    # key 'ura_dpm_apparent_high_ring' (cap 14 entries, keyed by ISO date).
    # -------------------------------------------------------------------------

    def _rolling_median_apparent_high(self) -> float | None:
        """Return median of the ring (most-recent 14 entries); None if fewer
        than MIN_DAYS entries.

        Below DPM_ROLLING_WINDOW_MIN_DAYS (7), the median is too noisy
        to trust — DPM falls back to the existing 'no_forecast_delta'
        skip reason, identical UX to a stale forecast. After 7+ entries
        accumulate (one per day post-deploy), DPM begins emitting.

        v4.7.18 D3 (load-bearing): the ring cap widened from 14 to 90
        entries to back the 90-day p25 used by `_p25_apparent_high()`.
        The 14-day median MUST continue to slice the most-recent 14
        entries via `ring[-DPM_ROLLING_WINDOW_DAYS:]` — without this
        slice the median silently becomes a 90-day median across a
        single deploy. Reviewer A explicitly stamps this line.
        """
        if len(self._apparent_high_ring) < DPM_ROLLING_WINDOW_MIN_DAYS:
            return None
        # v4.7.18 D3: median is computed over the most-recent 14 entries
        # of the now-widened ring, NOT over the full ring.
        values = [v for _, v in self._apparent_high_ring[-DPM_ROLLING_WINDOW_DAYS:]]
        return float(statistics.median(values))

    def _p25_apparent_high(self) -> float | None:
        """v4.7.18 D3: 25th percentile of apparent_high over the full 90-day
        ring. Backs the self-tuning `relax_ceiling` auto mode.

        Returns None when the ring has fewer than DPM_P25_MIN_DAYS (30)
        entries — auto mode then falls back to the moderate 90.0°F
        ceiling (see _resolve_relax_ceiling). 30 days is the minimum
        sample size for a stable 25th percentile in this climate
        context; below that the value is too noisy to use as a control
        signal.

        Uses `statistics.quantiles(values, n=4)[0]` (the first quartile
        cut) — order-invariant, matches the median's order-invariant
        property, and uses the inclusive method by default.
        """
        if len(self._apparent_high_ring) < DPM_P25_MIN_DAYS:
            return None
        values = [v for _, v in self._apparent_high_ring]
        try:
            return float(statistics.quantiles(values, n=4)[0])
        except (statistics.StatisticsError, IndexError):  # pragma: no cover
            return None

    async def _record_daily_apparent_high(
        self, date_iso: str, value: float,
    ) -> None:
        """Append today's apparent_high to the ring; dedupe by date; cap at
        DPM_ROLLING_WINDOW_MAX_DAYS (90); persist via Store.

        Called once per day from `_refresh_all_providers_locked` when a
        fresh forecast lands. Same-day calls update the existing entry
        rather than appending (forecast may be refreshed multiple times
        on the same calendar day).

        v4.7.18 D3: cap widened from 14 to 90 to back the 90-day p25
        used by `_p25_apparent_high()`. The 14-day median is preserved
        by slicing inside `_rolling_median_apparent_high`.
        """
        # Dedupe by date — replace if today already recorded
        for i, (existing_date, _) in enumerate(self._apparent_high_ring):
            if existing_date == date_iso:
                if self._apparent_high_ring[i][1] != value:
                    self._apparent_high_ring[i] = (date_iso, value)
                    await self._persist_ring()
                return
        # New date — append, evict oldest if over cap
        self._apparent_high_ring.append((date_iso, value))
        while len(self._apparent_high_ring) > DPM_ROLLING_WINDOW_MAX_DAYS:
            self._apparent_high_ring.pop(0)
        await self._persist_ring()

    async def _persist_ring(self) -> None:
        """Save the ring to HA Store. Cap is 14 entries → tiny write.

        Pre-deploy Tier 1 M3: log Store failures at WARNING level so a
        silent disk/permission/schema-corruption failure surfaces in HA
        logs. Without this the rolling window would degrade to in-memory
        only and the operator would never know — across the next restart
        DPM would silently revert to the 7-day cold-start no-op state.
        """
        try:
            await self._apparent_high_store.async_save(
                {"ring": [list(entry) for entry in self._apparent_high_ring]}
            )
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "WeatherProviderManager: DPM rolling-window persist failed — "
                "ring will not survive restart. Check disk/permissions.",
                exc_info=True,
            )

    async def _hydrate_rolling_window_from_store(self) -> None:
        """Load the ring from Store on startup; drop entries older than the
        90-day window staleness margin.

        v4.7.18 D3: cap widened 14 → 90. Staleness threshold widened
        accordingly (window + 7-day margin = 97 days) so the ring can
        grow toward 90 days post-deploy. Pre-v4.7.18 stores capped at
        14 entries → still load cleanly here (no upper-bound drop).
        """
        try:
            data = await self._apparent_high_store.async_load()
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "WeatherProviderManager: DPM rolling-window hydrate failed — "
                "starting with empty ring (DPM will no-op until 7 days collected).",
                exc_info=True,
            )
            return
        if not data or not isinstance(data, dict) or "ring" not in data:
            return
        # v4.7.17.2 fix-up A-H2: cutoff uses UTC to match the ring's UTC
        # date keys (recorded via dt_util.utcnow().date() at the
        # _record_daily_apparent_high call site).
        # v4.7.18 D3: cutoff widened to MAX_DAYS + 7-day margin (97
        # days) so the 90-day ring can grow naturally.
        cutoff_date = dt_util.utcnow().date() - timedelta(
            days=DPM_ROLLING_WINDOW_MAX_DAYS + 7
        )
        cleaned: list[tuple[str, float]] = []
        for entry in data["ring"]:
            try:
                date_iso, value = entry[0], entry[1]
                entry_date = datetime.fromisoformat(date_iso).date()
            except (ValueError, TypeError, IndexError):
                continue
            if entry_date < cutoff_date:
                continue
            try:
                cleaned.append((date_iso, float(value)))
            except (ValueError, TypeError):
                continue
        # v4.7.18 D3: cap to most-recent DPM_ROLLING_WINDOW_MAX_DAYS (90)
        # entries. Pre-v4.7.18 stores have ≤14 entries → no-op cap.
        # The 14-day median is preserved by `_rolling_median_apparent_high`
        # slicing `ring[-DPM_ROLLING_WINDOW_DAYS:]`.
        self._apparent_high_ring = cleaned[-DPM_ROLLING_WINDOW_MAX_DAYS:]
        _LOGGER.debug(
            "WeatherProviderManager: rolling window hydrated with %d entries",
            len(self._apparent_high_ring),
        )

    # -------------------------------------------------------------------------
    # State-change event handler (Bug #42: @callback-decorated bound method)
    # -------------------------------------------------------------------------

    @callback
    def _handle_provider_state_change(self, event) -> None:
        """Handle state-change event from a weather provider entity.

        Creates a task to re-probe all providers. Inline await inside a
        @callback is not allowed; we schedule the async work via
        hass.async_create_task with a named coroutine (not a lambda — Bug #42).
        """
        entity_id = event.data.get("entity_id", "")
        _LOGGER.debug("WeatherProviderManager: state change on %s", entity_id)
        # Bug #42: use hass.async_create_task with a named coroutine, NOT a lambda
        # WPM-C2: track the task so it can be cancelled on teardown (Bug #19)
        task = self.hass.async_create_task(
            self._refresh_all_providers(),
            name="ura_weather_manager_refresh",
        )
        self._pending_refresh_tasks.add(task)
        task.add_done_callback(self._pending_refresh_tasks.discard)
        self._maybe_hourly_catch_up(event, entity_id)

    @callback
    def _maybe_hourly_catch_up(self, event, entity_id: str) -> None:
        """Review B B-MED-1: a provider that was unavailable at setup has
        no ``_hourly`` rows and would wait up to FORECAST_REFRESH_MIN for
        the next timer. When such a provider becomes reachable, schedule
        ONE tracked hourly refresh. Discharge: no-op once the provider has
        rows (the 30-min timer owns freshness) or while a catch-up is
        already in flight (debounce). Tracked in _pending_refresh_tasks,
        cancelled by async_teardown."""
        if not entity_id or entity_id in self._hourly:
            return
        new_state = event.data.get("new_state")
        if new_state is None or new_state.state in ("unavailable", "unknown"):
            return
        pending = self._hourly_catch_up_task
        if pending is not None and not pending.done():
            return
        coro = self._refresh_hourly()
        task = self.hass.async_create_task(
            coro, name="ura_weather_manager_hourly_catch_up"
        )
        if not isinstance(task, asyncio.Future):
            coro.close()  # non-scheduling hass double: nothing to track
            return
        self._hourly_catch_up_task = task
        self._pending_refresh_tasks.add(task)
        task.add_done_callback(self._pending_refresh_tasks.discard)

    # -------------------------------------------------------------------------
    # EC storm Stage C D-C1 — hourly outlook (BACKUP provider policy)
    # -------------------------------------------------------------------------

    @callback
    def _on_hourly_timer(self, _now: Any) -> None:
        """Timer callback → tracked refresh task (WPM-C2, Bug #19/#42)."""
        coro = self._refresh_hourly()
        task = self.hass.async_create_task(coro, name="ura_weather_manager_hourly")
        if not isinstance(task, asyncio.Future):
            coro.close()  # non-scheduling hass double: nothing to track
            return
        self._pending_refresh_tasks.add(task)
        task.add_done_callback(self._pending_refresh_tasks.discard)

    async def _refresh_hourly(self) -> None:
        """Fetch hourly forecasts for every configured provider, WPM-C1 lock."""
        async with self._refresh_lock:
            await self._refresh_hourly_locked()

    async def _refresh_hourly_locked(self) -> None:
        providers = self._build_provider_list()
        ok = 0
        for eid in providers:
            if not eid:
                continue
            if not self._hourly_provider_reachable(eid):
                continue
            rows = await self._fetch_provider_hourly(eid)
            if not rows:
                # No hourly support / empty / failed: not usable, not an error.
                continue
            now = dt_util.utcnow()
            self._hourly[eid] = {"fetched_at": now, "rows": rows}
            self.hourly_fetched_at = now
            ok += 1
        self.hourly_providers_ok = ok

    def _hourly_provider_reachable(self, entity_id: str) -> bool:
        """Hourly-path health gate (Review A A-MED-1): refuse only an
        UNAVAILABLE provider. `STALE` (no report — last_reported /
        last_updated — within weather_staleness_max_hours; it used to be
        condition `last_changed`, fixed by URA-WEATHER-PROVIDERS-ALL-STALE-1)
        is still not the hourly freshness signal: hourly freshness is
        FORECAST_STALE_MIN on each provider's own `fetched_at`."""
        return self._check_provider_health(entity_id) != WeatherProviderHealth.UNAVAILABLE

    async def _fetch_provider_hourly(self, entity_id: str) -> dict[datetime, dict]:
        """``weather.get_forecasts type=hourly`` → {hour_utc: row}. Units
        normalized from the entity's own attributes: temperature → °F,
        precipitation amount → mm. {} on any error (Bug #19: awaited)."""
        try:
            # Stage E E3: bounded (runs under `_refresh_lock`).
            async with asyncio.timeout(FORECAST_FETCH_TIMEOUT_S):
                response = await self.hass.services.async_call(
                    "weather", "get_forecasts",
                    {"entity_id": entity_id, "type": "hourly"},
                    blocking=True, return_response=True,
                )
        except Exception:  # noqa: BLE001 — unsupported type raises; skip
            _LOGGER.debug("WPM hourly: get_forecasts failed for %s",
                          entity_id, exc_info=True)
            return {}
        forecasts = ((response or {}).get(entity_id) or {}).get("forecast") or []
        st = self.hass.states.get(entity_id)
        attrs = getattr(st, "attributes", {}) or {}
        t_unit = str(attrs.get("temperature_unit", "°F") or "°F")
        p_unit = str(attrs.get("precipitation_unit", "mm") or "mm")
        out: dict[datetime, dict] = {}
        for f in forecasts:
            try:
                when = dt_util.parse_datetime(str(f.get("datetime")))
            except Exception:  # noqa: BLE001
                when = None
            if when is None:
                continue
            if when.tzinfo is None:
                when = when.replace(tzinfo=dt_util.UTC)
            hour = dt_util.as_utc(when).replace(minute=0, second=0, microsecond=0)
            temp = _parse_float(f.get("temperature"))
            if temp is not None and "C" in t_unit:
                temp = temp * 9.0 / 5.0 + 32.0
            app = _parse_float(f.get("apparent_temperature"))
            if app is not None and "C" in t_unit:
                app = app * 9.0 / 5.0 + 32.0
            mm = _parse_float(f.get("precipitation"))
            if mm is not None:
                mm = mm * _PRECIP_TO_MM.get(p_unit.strip().lower(), 1.0)
            out[hour] = {
                "temp_f": temp,
                "apparent_f": app,
                "pop": _parse_float(f.get("precipitation_probability")),
                "mm": mm,
                "gust": _parse_float(f.get("wind_gust_speed")),
                "condition": f.get("condition"),
            }
        return out

    def hourly_outlook(self, start: datetime, end: datetime) -> Any:
        """Aggregate the hourly rows over ``[start, end)`` (D-C1).

        BACKUP policy (coordinator ruling 2026-10-16): for each hour slot use
        the FIRST provider in rank order that is currently healthy, fresh
        (fetched within FORECAST_STALE_MIN) and has a row for that hour —
        so OWM (48 h) covers the near hours and Open-Meteo the hours beyond
        its horizon. No cross-check. Returns ``inclement.Outlook`` or None
        when no slot is covered (all providers unhealthy / stale / never
        fetched / no hourly support).
        """
        from .inclement import Outlook
        now = dt_util.utcnow()
        usable: list[tuple[str, dict]] = []
        for eid in self._build_provider_list():
            data = self._hourly.get(eid)
            if not data:
                continue
            if (now - data["fetched_at"]).total_seconds() > FORECAST_STALE_MIN * 60:
                continue
            if not self._hourly_provider_reachable(eid):
                continue
            usable.append((eid, data["rows"]))
        if not usable:
            return None
        s_utc = dt_util.as_utc(start)
        e_utc = dt_util.as_utc(end)
        slot = s_utc.replace(minute=0, second=0, microsecond=0)
        temps: list[float] = []
        apps: list[float] = []
        pops: list[float] = []
        mms: list[float] = []
        gusts: list[float] = []
        conds: set[str] = set()
        sources: list[list[str]] = []
        hours = 0
        while slot < e_utc:
            for eid, rows in usable:
                row = rows.get(slot)
                if row is None:
                    continue
                hours += 1
                if row["temp_f"] is not None:
                    temps.append(row["temp_f"])
                if row.get("apparent_f") is not None:
                    apps.append(row["apparent_f"])
                if row["pop"] is not None:
                    pops.append(row["pop"])
                elif row["mm"] is not None:
                    mms.append(row["mm"])
                if row["gust"] is not None:
                    gusts.append(row["gust"])
                if row["condition"]:
                    conds.add(str(row["condition"]))
                iso = slot.isoformat()
                if sources and sources[-1][0] == eid:
                    sources[-1][2] = iso
                else:
                    sources.append([eid, iso, iso])
                break
            slot += timedelta(hours=1)
        if hours == 0:
            return None
        return Outlook(
            window_start=start, window_end=end, hours=hours,
            min_temp_f=min(temps) if temps else None,
            max_pop=max(pops) if pops else None,
            max_precip_mm_no_pop=max(mms) if mms else None,
            max_gust=max(gusts) if gusts else None,
            conditions=frozenset(conds),
            sources=tuple(tuple(x) for x in sources),
            min_apparent_f=min(apps) if apps else None,
        )

    # -------------------------------------------------------------------------
    # Read-only properties used by sensors
    # -------------------------------------------------------------------------

    def current_storm_condition(self, mode: str = "majority") -> StormConditionResult:
        """ConditionElector (D4) — cross-check current conditions across providers.

        Reads each configured provider's current ``state`` (the weather
        condition string, e.g. "lightning"). A provider is "stormy" when its
        condition is in the broadened ``_STORM_CONDITIONS`` set. Only HEALTHY /
        APPARENT_UNAVAILABLE providers are counted; unhealthy providers are
        excluded (a stale provider cannot block, per D-J).

        ``mode`` ∈ {"any", "majority", "unanimous"} selects the corroboration
        rule across the healthy stormy providers.
        """
        providers = self._build_provider_list()
        if not providers:
            legacy = self._options.get(CONF_ENERGY_WEATHER_ENTITY, DEFAULT_WEATHER_ENTITY)
            if legacy:
                providers = [legacy]

        healthy = 0
        stormy = 0
        contributing: list[str] = []
        for eid in providers:
            if not eid:
                continue
            health = self._check_provider_health(eid)
            if health not in (
                WeatherProviderHealth.HEALTHY,
                WeatherProviderHealth.APPARENT_UNAVAILABLE,
            ):
                continue
            healthy += 1
            try:
                state = self.hass.states.get(eid)
            except Exception:  # noqa: BLE001
                state = None
            if state is None:
                continue
            condition = str(state.state or "").strip().lower()
            if condition in _STORM_CONDITIONS:
                stormy += 1
                contributing.append(condition)

        mode = mode if mode in ("any", "majority", "unanimous") else "majority"
        if healthy == 0:
            is_stormy = False
        elif mode == "any":
            is_stormy = stormy >= 1
        elif mode == "unanimous":
            is_stormy = stormy == healthy and healthy >= 1
        else:  # majority
            is_stormy = stormy * 2 > healthy

        return StormConditionResult(
            is_stormy=is_stormy,
            healthy_provider_count=healthy,
            stormy_provider_count=stormy,
            contributing_conditions=tuple(contributing),
            mode_used=mode,
        )

    @property
    def active_provider(self) -> str | None:
        """Return entity_id of current active provider, or None."""
        return self._active_provider

    @property
    def provider_status_str(self) -> str:
        """Return sensor state string: entity_id, 'none', or 'all_stale'."""
        if self._active_provider:
            return self._active_provider
        providers = self._build_provider_list()
        if not providers:
            return "none"
        return "all_stale"

    @property
    def is_divergent(self) -> bool:
        """Return True when provider divergence exceeds threshold."""
        return self._divergent

    @property
    def divergence_f(self) -> float | None:
        """Return divergence magnitude in °F, or None when <2 providers."""
        return self._divergence_f

    @property
    def failover_reason(self) -> str:
        """Return reason for last failover."""
        return self._failover_reason

    @property
    def provider_health_map(self) -> dict[str, str]:
        """Return {entity_id: health_str} for all configured providers."""
        return {eid: str(h) for eid, h in self._provider_health.items()}

    @property
    def healthy_provider_count(self) -> int:
        """Return count of currently-healthy providers."""
        return sum(
            1 for h in self._provider_health.values()
            if h in (WeatherProviderHealth.HEALTHY, WeatherProviderHealth.APPARENT_UNAVAILABLE)
        )

    @property
    def total_provider_count(self) -> int:
        """Return total count of configured providers."""
        return len(self._build_provider_list())

    @property
    def apparent_confidence(self) -> str:
        """Return apparent_confidence from the cached forecast, or 'unavailable'."""
        if self._cached_forecast is None:
            return "unavailable"
        return self._cached_forecast.apparent_confidence

    def current_apparent_forecast_high(self) -> float | None:
        """Return the last-known apparent forecast high without triggering a refresh.

        WPM-H2: non-blocking accessor for sensor reads — sensors must never call
        get_today_forecast() (which forces a full refresh on every HA state poll).
        Returns None until the first successful probe.
        """
        if self._cached_forecast is None:
            return None
        return self._cached_forecast.apparent_high


# ─────────────────────────────────────────────────────────────────────────────
# Module-level helpers
# ─────────────────────────────────────────────────────────────────────────────

def _probe_apparent_temp_attrs(attrs: dict[str, Any]) -> float | None:
    """Probe a dict (forecast entry OR state.attributes) for apparent temperature.

    Provider mapping:
    - Met.no, Pirate Weather, OpenWeatherMap: apparent_temperature
    - NWS (older mapping): temperature_feels_like
    """
    for key in _APPARENT_TEMP_ATTRS:
        val = attrs.get(key)
        if val is not None:
            return _parse_float(val)
    return None


def _parse_float(val: Any) -> float | None:
    """Safe float parse; returns None on None or non-numeric."""
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None
