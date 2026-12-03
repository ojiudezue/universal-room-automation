"""EC strategy revision build 2 — R3b Discharge-To-Grid (DTG) reconciler.

PLANNING_ec_energy_strategy_revision.md REV 2 F7 + §8 + REV 3. ONE
level-triggered reconciler owns the Enphase cloud DTG schedule switch. It runs
on every EnergyCoordinator decision cycle (in the cycle's ``finally``, so an
exception in the decision body still reconciles toward OFF), independent of
``determine_mode`` and of observation mode for OFF:

* desired = the tick's captured ``BatteryStrategy._tick_dtg_desired`` (the
  ONE export_planned_today predicate + the peak-guard stop level), forced
  OFF in observation mode (ON is suppressed; OFF is a safety write);
* read-then-write: a service call is made only when the observed switch
  state differs from desired; a failed write is retried on the next tick
  (the level trigger IS the retry ladder);
* before arming: the schedule limit is written to the stop level (and
  re-written mid-window when the stop level moves by >=
  DTG_LIMIT_REWRITE_DEADBAND_PCT), and only TODAY's weekday switch is ON
  (an unattended schedule fires at most on that weekday);
* trip-wire: the live switch read ON outside a summer peak hour → one NM per
  day; DTG_MISMATCH_TICKS_UNHEALTHY consecutive mismatches → the leg is
  unhealthy for the rest of the local day (export not planned) + one NM;
* unload / EC teardown → best-effort OFF write.

Entities come from the operator's options (entity picker) and must exist in
the entity registry; no entity id is built or guessed here.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Awaitable, Callable

from homeassistant.core import HomeAssistant

from . import energy_const as _k

_LOGGER = logging.getLogger(__name__)

NotifyFn = Callable[[str, str, str], Awaitable[Any]]


class DtgReconciler:
    """Single writer of the DTG schedule switch (I-3, C4)."""

    def __init__(
        self,
        hass: HomeAssistant,
        config: dict[str, Any] | None,
        notify: NotifyFn | None = None,
    ) -> None:
        self.hass = hass
        cfg = config or {}
        self._cfg = {
            k: (str(cfg.get(k)).strip() if cfg.get(k) else None)
            for k in _k.CONF_ENERGY_DTG_ALL_ENTITY_KEYS
        }
        self._notify = notify
        self._mismatch_ticks = 0
        self._unhealthy_day: date | None = None
        self._last_observed_match = False
        self._last_limit_written: int | None = None
        self._days_armed_for: date | None = None
        self._outside_alert_day: date | None = None
        self._unhealthy_alert_day: date | None = None
        self.last_outcome: dict[str, Any] = {"action": "none"}
        self.write_count = 0

    # ── entity resolution (registry, never name parsing) ──
    def _eid(self, key: str) -> str | None:
        eid = self._cfg.get(key)
        if not eid:
            return None
        try:
            from homeassistant.helpers import entity_registry as er
            reg = er.async_get(self.hass)
            if reg.async_get(eid) is None:
                return None
        except Exception:  # noqa: BLE001 — no registry (tests/boot) → state check
            if self.hass.states.get(eid) is None:
                return None
        return eid

    @property
    def configured(self) -> bool:
        return self._eid(_k.CONF_ENERGY_DTG_SWITCH_ENTITY) is not None

    def healthy(self, today: date) -> bool:
        return (
            self.configured
            and self._unhealthy_day != today
            and self._last_observed_match
        )

    def _observe(self, eid: str) -> bool | None:
        st = self.hass.states.get(eid)
        if st is None:
            return None
        if st.state == "on":
            return True
        if st.state == "off":
            return False
        return None

    async def _call(self, domain: str, service: str, data: dict) -> bool:
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
            self.write_count += 1
            return True
        except Exception:  # noqa: BLE001 — retried next tick (level trigger)
            _LOGGER.warning("DTG write %s.%s %s failed", domain, service, data,
                            exc_info=True)
            return False

    async def _safe_notify(self, title: str, message: str, severity: str) -> None:
        if self._notify is None:
            return
        try:
            await self._notify(title, message, severity)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("DTG notify failed", exc_info=True)

    def _limit_step(self, eid: str) -> float:
        """The limit entity's `step` attribute, else the rung-1 fallback."""
        try:
            st = self.hass.states.get(eid)
            step = float(st.attributes.get("step")) if st is not None else 0.0
        except Exception:  # noqa: BLE001
            step = 0.0
        if not step or step <= 0:
            step = float(_k.DTG_LIMIT_STEP_PCT_FALLBACK)
        return step

    async def _prepare_arm(self, now: datetime, stop_level: int) -> None:
        """Limit before arm (F7 R2-H1) + today-only weekday arming (R2-H3a).
        REV 5: the stop is rounded UP to the limit's step (never below)."""
        import math
        edited = False
        limit = self._eid(_k.CONF_ENERGY_DTG_LIMIT_ENTITY)
        if limit is not None:
            step = self._limit_step(limit)
            stop_level = int(math.ceil(float(stop_level) / step) * step)
        if limit is not None and (
            self._last_limit_written is None
            or abs(int(stop_level) - self._last_limit_written)
            >= _k.DTG_LIMIT_REWRITE_DEADBAND_PCT
        ):
            sel = self._eid(_k.CONF_ENERGY_DTG_SCHEDULE_TYPE_ENTITY)
            if sel is not None:
                await self._call("select", "select_option", {
                    "entity_id": sel, "option": _k.DTG_SCHEDULE_TYPE_OPTION,
                })
            if await self._call("number", "set_value", {
                "entity_id": limit, "value": int(stop_level),
            }):
                self._last_limit_written = int(stop_level)
                edited = True
        today = now.date()
        if self._days_armed_for != today:
            wd = now.weekday()
            ok = True
            for i, key in enumerate(_k.CONF_ENERGY_DTG_DAY_SWITCH_ENTITIES):
                eid = self._eid(key)
                if eid is None:
                    continue
                want = i == wd
                if self._observe(eid) is not want:
                    ok = await self._call(
                        "switch", "turn_on" if want else "turn_off",
                        {"entity_id": eid},
                    ) and ok
                    edited = True
            if ok:
                self._days_armed_for = today
        if edited and _k.DTG_PRESS_SAVE_AFTER_EDIT:
            save = self._eid(_k.CONF_ENERGY_DTG_SAVE_ENTITY)
            if save is not None:
                await self._call("button", "press", {"entity_id": save})

    async def reconcile(
        self,
        now: datetime,
        desired: tuple[bool, int | None, str],
        *,
        observation_mode: bool,
        in_summer_peak: bool,
    ) -> dict[str, Any]:
        """One level-triggered reconcile. Never raises."""
        try:
            return await self._reconcile(
                now, desired, observation_mode=observation_mode,
                in_summer_peak=in_summer_peak,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.warning("DTG reconcile failed", exc_info=True)
            self._last_observed_match = False
            self.last_outcome = {"action": "error"}
            return self.last_outcome

    async def _reconcile(
        self, now, desired, *, observation_mode, in_summer_peak,
    ) -> dict[str, Any]:
        sw = self._eid(_k.CONF_ENERGY_DTG_SWITCH_ENTITY)
        if sw is None:
            self._last_observed_match = False
            self.last_outcome = {"action": "unconfigured"}
            return self.last_outcome
        want_on = bool(desired[0]) and not observation_mode
        stop = desired[1]
        observed = self._observe(sw)
        today = now.date()
        # Trip-wire: the LIVE switch ON outside a summer peak hour.
        if observed is True and not in_summer_peak and self._outside_alert_day != today:
            self._outside_alert_day = today
            await self._safe_notify(
                "Battery export schedule armed outside peak",
                "The Enphase Discharge-To-Grid schedule switch reads ON "
                "outside a summer 16:00-20:00 peak hour. URA is turning it "
                "off.",
                "high",
            )
        if want_on and stop is not None:
            await self._prepare_arm(now, int(stop))
        if observed is want_on:
            self._mismatch_ticks = 0
            self._last_observed_match = True
            self.last_outcome = {"action": "none", "state": observed}
            return self.last_outcome
        self._last_observed_match = False
        self._mismatch_ticks += 1
        ok = await self._call(
            "switch", "turn_on" if want_on else "turn_off", {"entity_id": sw},
        )
        if self._mismatch_ticks >= _k.DTG_MISMATCH_TICKS_UNHEALTHY:
            self._unhealthy_day = today
            if self._unhealthy_alert_day != today:
                self._unhealthy_alert_day = today
                await self._safe_notify(
                    "Battery export schedule not responding",
                    f"The Discharge-To-Grid switch did not reach "
                    f"{'ON' if want_on else 'OFF'} after "
                    f"{self._mismatch_ticks} attempts. Peak export is off "
                    "for the rest of today; OFF is retried every cycle.",
                    "high" if not want_on else "low",
                )
        self.last_outcome = {
            "action": "turn_on" if want_on else "turn_off",
            "ok": ok, "observed": observed, "reason": desired[2],
        }
        return self.last_outcome

    async def async_disarm(self) -> None:
        """Best-effort OFF on unload / EC teardown (F7 every-off-path)."""
        sw = self._eid(_k.CONF_ENERGY_DTG_SWITCH_ENTITY)
        if sw is None:
            return
        if self._observe(sw) is False:
            return
        await self._call("switch", "turn_off", {"entity_id": sw})
