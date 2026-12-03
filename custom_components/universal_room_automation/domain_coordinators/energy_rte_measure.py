"""EC strategy revision build 2 — monthly battery round-trip-efficiency
measure-and-warn (operator 2026-12-02). Never sets the RTE Number.

Method (docs/planning/AUDIT_ec_battery_rte_remeasure.md, simplified to a
30-day window of hourly long-term statistics):

* inputs: hourly ``sum`` of the Envoy lifetime battery charged / discharged
  counters (kWh, unit-converted by the recorder), resolved through the
  entity registry (platform ``enphase_envoy`` + translation key, preferring
  the device of the configured battery SOC entity) — never by name;
* per contiguous hour pair: dC, dD; a pair with a negative or above
  RTE_GLITCH_MAX_KWH_PER_H delta is a counter glitch and dropped;
* standby s = median dC over the hours with dD == 0 and
  0 <= dC < RTE_STANDBY_MAX_CHARGED_KWH_PER_H (the idle top-up booked as
  charged); needs >= RTE_MIN_STANDBY_HOURS such hours;
* RTE = sum dD / (sum dC - s x hours), over >= RTE_MEASURE_MIN_DAYS of
  valid hours and >= RTE_MEASURE_MIN_CHARGED_KWH net charged.

Not SOC-corrected: a 30-day window's stored-energy change (<= capacity) is
small against typical throughput; the min-charged bound keeps it bounded.
Fail closed: anything insufficient → measured None, no notice.
"""
from __future__ import annotations

import logging
import statistics as _stats
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable, Iterable

from . import energy_const as _k

_LOGGER = logging.getLogger(__name__)

ENVOY_PLATFORM = "enphase_envoy"
CHARGED_KEY = "lifetime_battery_charged"
DISCHARGED_KEY = "lifetime_battery_discharged"
STORE_KEY = "universal_room_automation.ec_rte_measure"


def _start_s(row: Any) -> float | None:
    st = row.get("start") if isinstance(row, dict) else None
    if isinstance(st, datetime):
        return st.timestamp()
    if isinstance(st, (int, float)):
        return float(st)
    return None


def measure_rte(
    charged_rows: Iterable[dict], discharged_rows: Iterable[dict],
) -> tuple[float | None, float | None]:
    """(rte, days) from hourly cumulative ``sum`` rows (kWh). Pure."""
    def _series(rows):
        out = {}
        for r in rows or ():
            t = _start_s(r)
            v = r.get("sum") if isinstance(r, dict) else None
            if t is None or v is None:
                continue
            try:
                out[t] = float(v)
            except (TypeError, ValueError):
                continue
        return out

    c = _series(charged_rows)
    d = _series(discharged_rows)
    ts = sorted(set(c) & set(d))
    sum_c = sum_d = 0.0
    hours = 0
    idle: list[float] = []
    for prev, cur in zip(ts, ts[1:]):
        if cur - prev != 3600:
            continue
        dc = c[cur] - c[prev]
        dd = d[cur] - d[prev]
        if (
            dc < 0 or dd < 0
            or dc > _k.RTE_GLITCH_MAX_KWH_PER_H
            or dd > _k.RTE_GLITCH_MAX_KWH_PER_H
        ):
            continue
        sum_c += dc
        sum_d += dd
        hours += 1
        if dd == 0 and dc < _k.RTE_STANDBY_MAX_CHARGED_KWH_PER_H:
            idle.append(dc)
    days = hours / 24.0
    if days < _k.RTE_MEASURE_MIN_DAYS or len(idle) < _k.RTE_MIN_STANDBY_HOURS:
        return (None, days)
    standby = _stats.median(idle)
    denom = sum_c - standby * hours
    if denom < _k.RTE_MEASURE_MIN_CHARGED_KWH:
        return (None, days)
    rte = sum_d / denom
    if not (0.0 < rte < 1.2):
        return (None, days)
    return (round(rte, 3), round(days, 1))


RTE_STATUS_ICONS = {
    "ok": "mdi:battery-check",
    "watch": "mdi:battery-alert-variant-outline",
    "drifted": "mdi:battery-alert",
}
RTE_STATUS_ICON_UNKNOWN = "mdi:battery-unknown"


def rte_status(measured: float | None, setting: float | None) -> str | None:
    """ok / watch / drifted by |measured - setting| (strict >), None when
    either is missing."""
    if measured is None or setting is None:
        return None
    drift = round(abs(float(measured) - float(setting)), 3)  # 3 dp: no float-noise flips at the band edge
    if drift > _k.RTE_MEASURE_WARN_DELTA:
        return "drifted"
    if drift > _k.RTE_STATUS_WATCH_DELTA:
        return "watch"
    return "ok"


def resolve_counter_entities(hass, soc_entity_id: str | None) -> tuple[str, str] | None:
    """(charged, discharged) entity ids via the entity registry: platform
    ``enphase_envoy`` + translation key; prefer the SOC entity's device;
    else exactly one enabled candidate each. None when ambiguous."""
    from homeassistant.helpers import entity_registry as er
    reg = er.async_get(hass)
    soc_dev = None
    if soc_entity_id:
        ent = reg.async_get(soc_entity_id)
        soc_dev = getattr(ent, "device_id", None) if ent else None
    found: dict[str, list] = {CHARGED_KEY: [], DISCHARGED_KEY: []}
    for ent in list(reg.entities.values()):
        if ent.platform != ENVOY_PLATFORM or ent.disabled_by is not None:
            continue
        if ent.translation_key in found:
            found[ent.translation_key].append(ent)

    def _pick(cands):
        same = [e for e in cands if soc_dev and e.device_id == soc_dev]
        if len(same) >= 1:
            return sorted(e.entity_id for e in same)[0]
        if len(cands) == 1:
            return cands[0].entity_id
        return None

    ch, dis = _pick(found[CHARGED_KEY]), _pick(found[DISCHARGED_KEY])
    if not ch or not dis:
        return None
    return (ch, dis)


class RteMeasurer:
    """Monthly background measure-and-warn. All recorder I/O runs on the
    recorder executor inside a tracked task; nothing on the decision tick."""

    def __init__(
        self,
        hass,
        battery,
        notify: Callable[[str, str, str], Awaitable[Any]] | None,
        soc_entity_id: str | None,
        created_at: datetime,
    ) -> None:
        self.hass = hass
        self._battery = battery
        self._notify = notify
        self._soc_entity_id = soc_entity_id
        self._created_at = created_at
        self._store = None
        self._loaded = False
        self._last_success: datetime | None = None
        self._last_attempt: datetime | None = None
        self._last_warn_month: str | None = None
        self._task = None
        battery._rte_measured = {
            "battery_rte_measured": None,
            "battery_rte_measured_at": None,
            "battery_rte_measured_days": None,
        }

    def _due(self, now: datetime) -> bool:
        if (now - self._created_at).total_seconds() < _k.RTE_MEASURE_STARTUP_DELAY_S:
            return False
        if self._last_attempt is not None and (now - self._last_attempt) < timedelta(days=1):
            return False
        if self._last_success is not None and (
            now - self._last_success
        ) < timedelta(days=_k.RTE_MEASURE_INTERVAL_DAYS):
            return False
        return True

    def maybe_schedule(self, now: datetime) -> None:
        """Sync; never awaits. Single-flight tracked task."""
        if self._task is not None and not self._task.done():
            return
        if self._loaded and not self._due(now):
            return
        if not self._loaded and (
            now - self._created_at
        ).total_seconds() < _k.RTE_MEASURE_STARTUP_DELAY_S:
            return
        self._task = self.hass.async_create_task(self.async_run(now))

    def cancel(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = None

    async def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            from homeassistant.helpers.storage import Store
            self._store = Store(self.hass, 1, STORE_KEY)
            data = await self._store.async_load() or {}
        except Exception:  # noqa: BLE001
            data = {}
        try:
            if data.get("last_success"):
                self._last_success = datetime.fromisoformat(data["last_success"])
            self._last_warn_month = data.get("last_warn_month")
            if isinstance(data.get("result"), dict):
                self._battery._rte_measured = dict(data["result"])
        except Exception:  # noqa: BLE001
            pass

    async def _save(self) -> None:
        if self._store is None:
            return
        try:
            await self._store.async_save({
                "last_success": self._last_success.isoformat()
                if self._last_success else None,
                "last_warn_month": self._last_warn_month,
                "result": dict(self._battery._rte_measured),
            })
        except Exception:  # noqa: BLE001
            _LOGGER.debug("RTE measure store save failed", exc_info=True)

    async def _query(self, start, ids: set[str]):
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.statistics import (
            statistics_during_period,
        )
        return await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass, start, None, set(ids), "hour", {"energy": "kWh"}, {"sum"},
        )

    async def async_run(self, now: datetime) -> dict[str, Any]:
        """One measurement. Never raises."""
        try:
            await self._load()
            if not self._due(now):
                return self._battery._rte_measured
            self._last_attempt = now
            components = getattr(getattr(self.hass, "config", None), "components", ())
            if "recorder" not in components:
                return self._battery._rte_measured
            ids = resolve_counter_entities(self.hass, self._soc_entity_id)
            if ids is None:
                _LOGGER.info("RTE measure: Envoy battery counters not resolvable")
                return self._battery._rte_measured
            start = now - timedelta(days=_k.RTE_MEASURE_WINDOW_DAYS)
            res = await self._query(start, set(ids)) or {}
            rte, days = measure_rte(res.get(ids[0]) or [], res.get(ids[1]) or [])
            if rte is None:
                self._battery._rte_measured = {
                    "battery_rte_measured": None,
                    "battery_rte_measured_at": now.isoformat(),
                    "battery_rte_measured_days": days,
                }
                return self._battery._rte_measured
            self._battery._rte_measured = {
                "battery_rte_measured": rte,
                "battery_rte_measured_at": now.isoformat(),
                "battery_rte_measured_days": days,
            }
            self._last_success = now
            setting = float(self._battery.round_trip_efficiency)
            month = now.strftime("%Y-%m")
            if (
                rte_status(rte, setting) == "drifted"
                and self._last_warn_month != month
                and self._notify is not None
            ):
                self._last_warn_month = month
                # Fix-up A-LOW-5: persist before notifying, so a raising
                # notify cannot lose the result / warn month.
                await self._save()
                await self._notify(
                    "Battery round-trip efficiency differs from the setting",
                    f"Measured {rte:.2f} over the last {days:.0f} days "
                    f"(standby excluded) vs the setting {setting:.2f}. "
                    "Consider updating Battery Round-Trip Efficiency.",
                    "low",
                )
            else:
                await self._save()
        except Exception:  # noqa: BLE001
            _LOGGER.warning("RTE measure failed", exc_info=True)
        return self._battery._rte_measured
