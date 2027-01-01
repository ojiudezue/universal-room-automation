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

import asyncio
import logging
import math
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
        self._last_limit_written: int | None = None
        # Fix-up (B-LOW-1, A-MED-2, B-MED-2): the local day URA itself
        # last wrote the switch ON (persisted by the coordinator).
        self.armed_day: date | None = None
        # Fix-up (D-HIGH-2 / B-MED-1): set BEFORE the teardown disarm; a
        # closed reconciler never writes ON again.
        self.closed = False
        self._in_flight = False
        self._days_armed_for: date | None = None
        self._outside_alert_day: date | None = None
        # G2: the local day the stray-armed (hands-off) notice last fired.
        self._stray_alert_day: date | None = None
        # G3: the last _call raised but its write is observed landed.
        self._last_call_landed = False
        self._unhealthy_alert_day: date | None = None
        # DTG-UNREACHABLE-FALSE-PAGE-1: the last definite on/off reading of
        # the switch (None until it has been read on or off).
        self._last_read: bool | None = None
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
        """The leg is NOT FAILING (fix-up A-CRIT-1): configured, not latched
        unhealthy today, and fewer than DTG_MISMATCH_TICKS_UNHEALTHY
        consecutive unconfirmed writes. A tick that just wrote is not a
        failure (the old "last tick matched" rule fed back into the plan and
        flapped the switch every ~3 ticks)."""
        return (
            self.configured
            and self._unhealthy_day != today
            and self._mismatch_ticks < _k.DTG_MISMATCH_TICKS_UNHEALTHY
        )

    def _count_failure(self, today: date) -> bool:
        """One more unconfirmed tick; True when this tick latches unhealthy."""
        self._mismatch_ticks += 1
        if self._mismatch_ticks >= _k.DTG_MISMATCH_TICKS_UNHEALTHY:
            self._unhealthy_day = today
            if self._unhealthy_alert_day != today:
                self._unhealthy_alert_day = today
                return True
        return False

    def _observe(self, eid: str) -> bool | None:
        st = self.hass.states.get(eid)
        if st is None:
            return None
        if st.state == "on":
            return True
        if st.state == "off":
            return False
        return None

    def _landed(self, domain: str, service: str, data: dict) -> bool:
        """G3 (v5.108.49): after a RAISED write, does the target entity
        already read the requested state? B0 showed the vendor integration
        answers 400 on writes that still land. Only an exact read counts;
        a lagging/unknown read stays a failure (level-triggered retry)."""
        eid = data.get("entity_id")
        st = self.hass.states.get(eid) if eid else None
        if st is None:
            return False
        if domain == "switch" and service in ("turn_on", "turn_off"):
            return st.state == ("on" if service == "turn_on" else "off")
        if domain == "select" and service == "select_option":
            return st.state == data.get("option")
        if domain == "number" and service == "set_value":
            try:
                return (
                    abs(float(st.state) - float(data.get("value")))
                    <= _k.DTG_LANDED_NUMBER_TOLERANCE
                )
            except (TypeError, ValueError):
                return False
        return False

    async def _call(self, domain: str, service: str, data: dict) -> bool:
        self._last_call_landed = False
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
            self.write_count += 1
            return True
        except Exception:  # noqa: BLE001 — retried next tick (level trigger)
            if self._landed(domain, service, data):
                _LOGGER.debug(
                    "DTG write %s.%s %s raised but the entity already reads "
                    "the requested state; counted ok", domain, service, data,
                    exc_info=True,
                )
                self.write_count += 1
                self._last_call_landed = True
                return True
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

    def _live_limit(self, eid: str) -> float | None:
        """The limit entity's live value (fix-up D-MED-4), or None."""
        st = self.hass.states.get(eid)
        try:
            return float(st.state) if st is not None else None
        except (TypeError, ValueError):
            return None

    async def _prepare_arm(self, now: datetime, stop_level: int) -> bool:
        """Limit before arm (F7 R2-H1) + today-only weekday arming (R2-H3a).
        REV 5: the stop is rounded UP to the limit's step (never below).
        Returns True only when every required write succeeded (fix-up
        D-MED-3): the caller writes ON only then; a failure is retried next
        tick and `_last_limit_written` is not recorded.

        Limit rewrite rule (fix-ups D-MED-2/D-MED-4/D-LOW-1): written when the
        LIVE limit reads unknown or below the stop, or the stop moved by >=
        DTG_LIMIT_REWRITE_DEADBAND_PCT from the last write. The deadband only
        suppresses a rewrite when the live limit is already at/above the
        stop, so a limit below the stop is never accepted."""
        edited = False
        ok = True
        limit = self._eid(_k.CONF_ENERGY_DTG_LIMIT_ENTITY)
        if limit is not None:
            step = self._limit_step(limit)
            stop_level = int(math.ceil(float(stop_level) / step) * step)
            live = self._live_limit(limit)
            if (
                live is None or live < stop_level
                or self._last_limit_written is None
                or abs(int(stop_level) - self._last_limit_written)
                >= _k.DTG_LIMIT_REWRITE_DEADBAND_PCT
            ):
                self._last_limit_written = None
                sel = self._eid(_k.CONF_ENERGY_DTG_SCHEDULE_TYPE_ENTITY)
                if sel is not None:
                    ok = await self._call("select", "select_option", {
                        "entity_id": sel, "option": _k.DTG_SCHEDULE_TYPE_OPTION,
                    }) and ok
                if ok and await self._call("number", "set_value", {
                    "entity_id": limit, "value": int(stop_level),
                }):
                    edited = True
                    pending_limit = int(stop_level)
                else:
                    ok = False
                    pending_limit = None
            else:
                pending_limit = None
        else:
            pending_limit = None
        today = now.date()
        if ok and self._days_armed_for != today:
            wd = now.weekday()
            days_ok = True
            for i, key in enumerate(_k.CONF_ENERGY_DTG_DAY_SWITCH_ENTITIES):
                eid = self._eid(key)
                if eid is None:
                    continue
                want = i == wd
                if self._observe(eid) is not want:
                    days_ok = await self._call(
                        "switch", "turn_on" if want else "turn_off",
                        {"entity_id": eid},
                    ) and days_ok
                    edited = True
            if days_ok:
                self._days_armed_for = today
            ok = ok and days_ok
        if ok and edited and _k.DTG_PRESS_SAVE_AFTER_EDIT:
            save = self._eid(_k.CONF_ENERGY_DTG_SAVE_ENTITY)
            if save is not None:
                if not await self._call("button", "press", {"entity_id": save}):
                    ok = False
                    self._days_armed_for = None
        if ok and pending_limit is not None:
            self._last_limit_written = pending_limit
        return ok

    async def reconcile(
        self,
        now: datetime,
        desired: tuple[bool, int | None, str],
        *,
        observation_mode: bool,
        in_summer_peak: bool,
        feature_enabled: bool = True,
    ) -> dict[str, Any]:
        """One level-triggered reconcile. Never raises; bounded by
        DTG_RECONCILE_TIMEOUT_S (fix-up B-MED-3: a hung cloud call never
        blocks the EC tick; a timeout counts as an unconfirmed tick)."""
        self._in_flight = True
        try:
            async with asyncio.timeout(_k.DTG_RECONCILE_TIMEOUT_S):
                return await self._reconcile(
                    now, desired, observation_mode=observation_mode,
                    in_summer_peak=in_summer_peak,
                    feature_enabled=feature_enabled,
                )
        except TimeoutError:
            _LOGGER.warning("DTG reconcile timed out after %ss",
                            _k.DTG_RECONCILE_TIMEOUT_S)
            if self._count_failure(now.date()):
                await self._alert_unhealthy(False)
            self.last_outcome = {"action": "timeout"}
            return self.last_outcome
        except Exception:  # noqa: BLE001
            _LOGGER.warning("DTG reconcile failed", exc_info=True)
            self._count_failure(now.date())
            self.last_outcome = {"action": "error"}
            return self.last_outcome
        finally:
            self._in_flight = False

    async def _alert_unhealthy(self, want_on: bool) -> None:
        await self._safe_notify(
            "Battery export schedule not responding",
            f"The Discharge-To-Grid switch did not reach "
            f"{'ON' if want_on else 'OFF'} after "
            f"{self._mismatch_ticks} attempts. Peak export is off "
            "for the rest of today; OFF is retried every cycle.",
            "high" if not want_on else "low",
        )

    async def _reconcile(
        self, now, desired, *, observation_mode, in_summer_peak,
        feature_enabled=True,
    ) -> dict[str, Any]:
        sw = self._eid(_k.CONF_ENERGY_DTG_SWITCH_ENTITY)
        if sw is None:
            self.last_outcome = {"action": "unconfigured"}
            return self.last_outcome
        today = now.date()
        # DTG-UNREACHABLE-FALSE-PAGE-1: remember the last definite reading
        # (every path, before any write; reads only).
        read = self._observe(sw)
        if read is not None:
            self._last_read = read
        # Fix-up B-LOW-1: with Summer Peak Export OFF the schedule is the
        # operator's (Enphase app) unless URA armed it today: hands off.
        if not feature_enabled and self.armed_day != today:
            self._mismatch_ticks = 0
            # G2 (v5.108.49): never write the switch here, but a schedule
            # armed outside URA would export at the vendor window: tell the
            # operator once per local day.
            if self._observe(sw) is True:
                if self._stray_alert_day != today:
                    self._stray_alert_day = today
                    await self._safe_notify(
                        "Battery export schedule armed outside URA",
                        "The Enphase Discharge-To-Grid schedule is ON while "
                        "URA's Summer Peak Export is OFF, so URA is not "
                        "managing it and the battery will export at the "
                        "schedule's vendor window. Disable it in the Enphase "
                        "app unless that is intended.",
                        "medium",
                    )
                self.last_outcome = {"action": "hands_off", "stray_armed": True}
                return self.last_outcome
            self.last_outcome = {"action": "hands_off"}
            return self.last_outcome
        # Fix-up D-MED-1 / D-HIGH-2: ON needs the tick's desire AND a summer
        # peak (evaluated now, with the arm-ahead probe) AND live mode AND
        # an open reconciler.
        want_on = (
            bool(desired[0]) and bool(in_summer_peak)
            and not observation_mode and not self.closed
        )
        stop = desired[1]
        observed = self._observe(sw)
        # Trip-wire: the LIVE switch ON outside a summer peak hour. Fix-up
        # A-MED-2: when URA armed it today, the first post-window OFF is
        # expected; alert only if that OFF write fails (below).
        expected_off = self.armed_day == today
        if (
            observed is True and not in_summer_peak and not expected_off
            and self._outside_alert_day != today
        ):
            self._outside_alert_day = today
            await self._alert_outside()
        if want_on and stop is not None:
            if not await self._prepare_arm(now, int(stop)):
                # D-MED-3: never arm on an unconfirmed limit/schedule edit.
                # Already ON with a limit below the stop: stand down.
                if observed is True:
                    await self._call("switch", "turn_off", {"entity_id": sw})
                latched = self._count_failure(today)
                if latched:
                    await self._alert_unhealthy(True)
                self.last_outcome = {"action": "arm_prep_failed",
                                     "observed": observed}
                return self.last_outcome
        if observed is want_on:
            self._mismatch_ticks = 0
            # v5.108.49 review B M1: a raised ON that lands only after HA's
            # state lag (~3.5 min in B0) is confirmed here, a tick later.
            # Adopt it as URA's arm so the stop/peak-end OFF and the
            # feature-off-mid-window disarm still see "URA armed it today".
            if want_on and not self.closed:
                self.armed_day = today
            self.last_outcome = {"action": "none", "state": observed}
            return self.last_outcome
        if want_on:
            # An ON attempt (even one that raises: the vendor can answer 400
            # on a write that lands) voids the remembered OFF reading, so a
            # drop right after it still pages. Holds across midnight too.
            self._last_read = None
        ok = await self._call(
            "switch", "turn_on" if want_on else "turn_off", {"entity_id": sw},
        )
        landed = self._last_call_landed
        held = False
        if want_on and ok:
            if self.closed:
                # D-HIGH-2: torn down while the ON write was in flight.
                await self._call("switch", "turn_off", {"entity_id": sw})
            else:
                self.armed_day = today
        if (
            not want_on and not ok and observed is True and not in_summer_peak
            and expected_off and self._outside_alert_day != today
        ):
            self._outside_alert_day = today
            await self._alert_outside()
        if ok and landed:
            # G3: a raised write observed landed is a confirmed tick.
            self._mismatch_ticks = 0
        elif self._count_failure(today):
            if (
                not want_on and observed is None
                and self._last_read is False and self.armed_day != today
            ):
                # DTG-UNREACHABLE-FALSE-PAGE-1: the switch cannot be read
                # (cloud drop), its last real reading was OFF and URA did not
                # arm it today: hold the HIGH page. The latch, the retry
                # writes and healthy() are unchanged; re-opening the alert
                # day lets a later ON reading / failed OFF page the same day.
                self._unhealthy_alert_day = None
                held = True
            else:
                await self._alert_unhealthy(want_on)
        self.last_outcome = {
            "action": "turn_on" if want_on else "turn_off",
            "ok": ok, "observed": observed, "reason": desired[2],
        }
        if held:
            self.last_outcome["page_held"] = True
        return self.last_outcome

    async def _alert_outside(self) -> None:
        await self._safe_notify(
            "Battery export schedule armed outside peak",
            "The Enphase Discharge-To-Grid schedule switch reads ON "
            "outside a summer 16:00-20:00 peak hour. URA is turning it "
            "off.",
            "high",
        )

    async def async_disarm(
        self, now: datetime | None = None, *, feature_enabled: bool = True,
    ) -> None:
        """Best-effort OFF on unload / EC teardown / HA stop (F7 every-off-
        path). Sets `closed` FIRST (fix-up D-HIGH-2): no later reconcile can
        write ON, and an ON write already in flight is undone by its own
        reconcile. Writes OFF when a reconcile is in flight, when URA armed
        it today, or when the feature is ON and the switch is not read OFF
        (B-LOW-1: an operator's own arming with the feature OFF is left)."""
        self.closed = True
        sw = self._eid(_k.CONF_ENERGY_DTG_SWITCH_ENTITY)
        if sw is None:
            return
        today = now.date() if now is not None else None
        ours = today is not None and self.armed_day == today
        if not (self._in_flight or ours or (
            feature_enabled and self._observe(sw) is not False
        )):
            return
        await self._call("switch", "turn_off", {"entity_id": sw})
