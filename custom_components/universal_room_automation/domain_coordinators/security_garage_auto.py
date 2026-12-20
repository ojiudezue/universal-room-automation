"""GARAGE-ARRIVE-DEPART-AUTO-1 D1 + D2 (PLANNING_garage_arrive_depart.md rev 2).

``GarageAutoController`` is owned by the SecurityCoordinator. It is the ONE
place a URA garage command is issued (``_issue_garage_command``):

* INV-G6 (a close never raises a door): refuse a door whose cover platform is
  not in ``GARAGE_DISCRETE_COMMAND_PLATFORMS`` (registry ``platform``) or whose
  state is not a known ``open`` / ``closed``; a door stuck in
  ``opening`` / ``closing`` past ``GARAGE_TRAVEL_MAX_S`` is marked unhealthy.
* INV-G4 (one closer at a time): a per-door in-flight lock and no second
  command within ``GARAGE_CLOSE_READBACK_S`` of the last one.
* INV-G3 (no close onto a person or car), skipped only for a security-alert
  lockdown: :meth:`close_blockers`.
* Seam C4: every command is noted in the URA-command ledger BEFORE the call
  (local ring + the calibrator when one is loaded).

Callers: the SC periodic sweep and lockdown (``security.py`` drain in
``evaluate``), D1 (empty-garage close, :meth:`_on_tick`) and D2 (departure
fast-close). No other URA code path closes or opens a garage.

Every input is resolved through the registries and room config; no entity
name is parsed. Zero configured garages = no listeners, inert.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from datetime import datetime, timedelta
from typing import Any, Callable

from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from ..const import (
    CONF_AREA_ID,
    CONF_ENTRY_TYPE,
    CONF_GARAGE_AUTO_CLOSE_ENABLED,
    CONF_GARAGE_DEPART_CLOSE_S,
    CONF_GARAGE_EMPTY_CLOSE_MIN,
    CONF_GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY,
    CONF_GARAGE_MANUAL_OPEN_HOLDOFF_MIN,
    CONF_MMWAVE_SENSORS,
    CONF_MOTION_SENSORS,
    CONF_OCCUPANCY_SENSORS,
    CONF_ROOM_CAMERAS,
    DEFAULT_GARAGE_AUTO_CLOSE_ENABLED,
    DOMAIN,
    ENTRY_TYPE_ROOM,
    GARAGE_AUTO_TICK_S,
    GARAGE_CLOSE_ACTION_PREFIX,
    GARAGE_CLOSE_CLEAR_S,
    GARAGE_CLOSE_READBACK_S,
    GARAGE_DEPART_BIND_S,
    GARAGE_DEPART_CLOSE_S,
    GARAGE_DEPART_EDGE_HOLD_S,
    GARAGE_DEPART_STALE_SOURCE_S,
    GARAGE_DIAG_RING_MAX,
    GARAGE_DISCRETE_COMMAND_PLATFORMS,
    GARAGE_EMPTY_CLOSE_MIN,
    GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY,
    GARAGE_INPUT_DEAD_GRACE_S,
    GARAGE_INPUT_RESOLVE_TTL_S,
    GARAGE_MANUAL_OPEN_HOLDOFF_MIN,
    GARAGE_TRAVEL_MAX_S,
    GARAGE_URA_ATTRIBUTION_S,
    GARAGE_VEHICLE_CLEAR_S,
    SECURITY_LOCK_RETRY_CAP,
    STATE_OCCUPIED,
)

_LOGGER = logging.getLogger(__name__)

_UNKNOWN = frozenset({"unknown", "unavailable"})
_TRAVEL = frozenset({"opening", "closing"})

# Outcomes of _issue_garage_command (also the ledger / diag vocabulary).
SENT = "sent"
OBSERVATION = "observation"


class _DoorInputs:
    """Resolved occupancy / vehicle inputs of one door's garage room(s)."""

    __slots__ = ("inputs", "still", "room_coords", "vehicle", "resolved_at")

    def __init__(self) -> None:
        self.inputs: list[str] = []
        self.still: set[str] = set()
        self.room_coords: list[Any] = []
        self.vehicle: list[str] = []
        self.resolved_at: datetime | None = None

    @property
    def has_room(self) -> bool:
        return bool(self.inputs) or bool(self.room_coords)

    @property
    def has_still(self) -> bool:
        return bool(self.still)


class GarageAutoController:
    """D1 / D2 + the single garage command helper (see module docstring)."""

    def __init__(
        self,
        hass: Any,
        sc: Any,
        *,
        now: Callable[[], datetime] | None = None,
        call_later: Callable[..., Any] | None = None,
        track_state: Callable[..., Any] | None = None,
        track_interval: Callable[..., Any] | None = None,
        entity_registry: Callable[[], Any] | None = None,
        device_registry: Callable[[], Any] | None = None,
        camera_legs: Callable[[list[str]], tuple[list[str], list[str]]] | None = None,
    ) -> None:
        self._hass = hass
        self._sc = sc
        self._now = now or dt_util.utcnow
        if call_later is None:
            from homeassistant.helpers.event import async_call_later as call_later
        if track_state is None:
            from homeassistant.helpers.event import (
                async_track_state_change_event as track_state,
            )
        if track_interval is None:
            from homeassistant.helpers.event import (
                async_track_time_interval as track_interval,
            )
        self._call_later = call_later
        self._track_state = track_state
        self._track_interval = track_interval
        self._er_fn = entity_registry or self._default_er
        self._dr_fn = device_registry or self._default_dr
        self._camera_legs_fn = camera_legs or self._default_camera_legs

        self._doors: list[str] = list(getattr(sc, "_garage_entities", None) or [])
        self._locks: dict[str, asyncio.Lock] = {}
        self._last_cmd: dict[str, tuple[str, datetime]] = {}
        self._holdoff_until: dict[str, datetime] = {}
        # Who stamped the hold-off: "manual" (a person opened the door). A
        # future D4 auto-open stamps "auto_open", which no close may skip.
        self._holdoff_kind: dict[str, str] = {}
        self._opened_at: dict[str, datetime] = {}
        self._unhealthy: dict[str, str] = {}
        self._close_failures: dict[str, int] = {}
        self._nm_sent: dict[str, str] = {}  # key -> ISO date of last page
        self._inputs_cache: dict[str, _DoorInputs] = {}
        # D2: person -> {"edge_at": datetime, "unsub": callable}
        self._depart_hold: dict[str, dict[str, Any]] = {}
        # D2: door -> {"deadline": datetime, "due": datetime, "person": str}
        self._depart_pending: dict[str, dict[str, Any]] = {}
        self._readback_unsubs: dict[str, Any] = {}
        # Amendment 2: door -> open-episode key (the door's open stamp) for
        # which the "can't confirm empty" notice was already sent.
        self._ask_sent: dict[str, str] = {}
        self._depart_due_unsubs: dict[str, Any] = {}
        self.ledger: deque = deque(maxlen=GARAGE_DIAG_RING_MAX)
        self.last_decision: dict[str, Any] = {}
        self._unsubs: list[Any] = []
        self._tasks: set[asyncio.Task] = set()
        self._setup_at: datetime | None = None
        self._torn_down = False

    # ------------------------------------------------------------------ setup

    def _default_er(self) -> Any:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

        return er.async_get(self._hass)

    def _default_dr(self) -> Any:
        from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

        return dr.async_get(self._hass)

    def _default_camera_legs(self, cams: list[str]) -> tuple[list[str], list[str]]:
        """(person legs, vehicle legs) of the room cameras, via the camera
        resolver (registry device + correlation ladder)."""
        from ..camera_resolver import CameraResolver  # noqa: PLC0415

        resolver = CameraResolver(
            self._er_fn(), self._dr_fn(), state_getter=self._hass.states.get
        )
        person: list[str] = []
        for fusion in resolver.resolve_operator_declaration(list(cams)):
            person.extend(fusion.person_binary_sensor_entity_ids())
        vehicle: list[str] = []
        for cam in cams:
            try:
                vehicle.extend(
                    leg.entity_id for leg in resolver.resolve_detection_legs(cam, "vehicle")
                )
            except Exception:  # noqa: BLE001 — one camera never breaks the rest
                _LOGGER.debug("Garage auto: vehicle legs failed for %s", cam, exc_info=True)
        return sorted(set(person)), sorted(set(vehicle))

    async def async_setup(self) -> None:
        self._setup_at = self._now()
        if not self._doors:
            _LOGGER.info("Garage auto: no garage covers configured; inert")
            return
        now = self._now()
        hold_s = self._manual_holdoff_s()
        for door in self._doors:
            st = self._hass.states.get(door)
            lc = getattr(st, "last_changed", None)
            if st is not None and st.state == "open" and isinstance(lc, datetime):
                # Restart safety: a door opened shortly before the restart
                # keeps its manual-open hold-off and its departure binding.
                self._opened_at[door] = lc
                if hold_s > 0 and lc + timedelta(seconds=hold_s) > now:
                    self._holdoff_until[door] = lc + timedelta(seconds=hold_s)
                    self._holdoff_kind[door] = "manual"
        self._unsubs.append(
            self._track_state(self._hass, list(self._doors), self._on_door_state)
        )
        persons = [
            s.entity_id for s in self._hass.states.async_all("person")
            if getattr(s, "entity_id", None)
        ]
        if persons:
            self._unsubs.append(
                self._track_state(self._hass, persons, self._on_person_state)
            )
        self._unsubs.append(
            self._track_interval(
                self._hass, self._on_tick_cb, timedelta(seconds=GARAGE_AUTO_TICK_S)
            )
        )

    async def async_teardown(self) -> None:
        self._torn_down = True
        for unsub in self._unsubs:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                pass
        self._unsubs.clear()
        for hold in self._depart_hold.values():
            try:
                hold["unsub"]()
            except Exception:  # noqa: BLE001
                pass
        self._depart_hold.clear()
        self._depart_pending.clear()
        for unsub in [*self._readback_unsubs.values(), *self._depart_due_unsubs.values()]:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                pass
        self._readback_unsubs.clear()
        self._depart_due_unsubs.clear()
        for task in list(self._tasks):
            task.cancel()
        self._tasks.clear()

    def _spawn(self, coro: Any) -> None:
        try:
            task = self._hass.async_create_task(coro)
        except Exception:  # noqa: BLE001
            coro.close()
            return
        if isinstance(task, asyncio.Task):
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    # ------------------------------------------------------------------ knobs

    def _cfg(self) -> dict[str, Any]:
        try:
            cfg = self._sc._cm_cfg()
        except Exception:  # noqa: BLE001
            return {}
        return cfg if isinstance(cfg, dict) else {}

    def _num(self, key: str, default: float) -> float:
        try:
            val = float(self._cfg().get(key, default))
        except (TypeError, ValueError):
            return float(default)
        return val if val >= 0 else float(default)

    def auto_close_enabled(self) -> bool:
        return bool(self._cfg().get(
            CONF_GARAGE_AUTO_CLOSE_ENABLED, DEFAULT_GARAGE_AUTO_CLOSE_ENABLED
        ))

    def _manual_holdoff_s(self) -> float:
        return self._num(
            CONF_GARAGE_MANUAL_OPEN_HOLDOFF_MIN, GARAGE_MANUAL_OPEN_HOLDOFF_MIN
        ) * 60.0

    def _empty_dwell_s(self, has_still: bool) -> float:
        if has_still:
            # Number min is 1 (plan §7); a stored 0 is clamped to 1 minute.
            return max(1.0, self._num(CONF_GARAGE_EMPTY_CLOSE_MIN, GARAGE_EMPTY_CLOSE_MIN)) * 60.0
        return max(1.0, self._num(
            CONF_GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY, GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY
        )) * 60.0

    def _sc_live(self) -> bool:
        if self._torn_down or getattr(self._sc, "_shutting_down", False):
            return False
        return bool(getattr(self._sc, "enabled", True))

    # ------------------------------------------------------------- inputs

    def _door_area(self, door: str) -> str | None:
        try:
            from ..camera_resolver import resolve_area_id_for_entity  # noqa: PLC0415

            return resolve_area_id_for_entity(self._er_fn(), self._dr_fn(), door)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Garage auto: area lookup failed for %s", door, exc_info=True)
            return None

    def door_inputs(self, door: str) -> _DoorInputs:
        """The garage room(s) of ``door`` = room entries whose configured
        ``area_id`` is the door's registry area (entity, else device)."""
        now = self._now()
        cached = self._inputs_cache.get(door)
        if (
            cached is not None and cached.resolved_at is not None
            and (now - cached.resolved_at).total_seconds() < GARAGE_INPUT_RESOLVE_TTL_S
        ):
            return cached
        res = _DoorInputs()
        res.resolved_at = now
        area = self._door_area(door)
        if area:
            try:
                entries = list(self._hass.config_entries.async_entries(DOMAIN))
            except Exception:  # noqa: BLE001
                entries = []
            cams: list[str] = []
            for entry in entries:
                cfg = {**(entry.data or {}), **(entry.options or {})}
                if cfg.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_ROOM:
                    continue
                if cfg.get(CONF_AREA_ID) != area:
                    continue
                coord = (self._hass.data.get(DOMAIN) or {}).get(
                    getattr(entry, "entry_id", None)
                )
                if coord is not None:
                    res.room_coords.append(coord)
                for key in (CONF_MOTION_SENSORS, CONF_MMWAVE_SENSORS, CONF_OCCUPANCY_SENSORS):
                    raw = cfg.get(key) or []
                    if isinstance(raw, str):
                        raw = [raw]
                    for eid in raw:
                        if isinstance(eid, str) and eid and eid not in res.inputs:
                            res.inputs.append(eid)
                            if self._is_still_holder(cfg, eid):
                                res.still.add(eid)
                raw_cams = cfg.get(CONF_ROOM_CAMERAS) or []
                cams.extend(c for c in raw_cams if isinstance(c, str) and c)
            if cams:
                try:
                    person, vehicle = self._camera_legs_fn(sorted(set(cams)))
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("Garage auto: camera legs failed", exc_info=True)
                    person, vehicle = [], []
                for eid in person:
                    if eid not in res.inputs:
                        res.inputs.append(eid)
                    res.still.add(eid)  # a camera holds a still person
                res.vehicle = list(vehicle)
        self._inputs_cache[door] = res
        return res

    def _is_still_holder(self, room_cfg: dict[str, Any], eid: str) -> bool:
        try:
            from ..fan_veto import resolve_sensor_family  # noqa: PLC0415
            from .sensor_capability import (  # noqa: PLC0415
                derive_capability,
                is_still_holder,
            )

            return is_still_holder(
                derive_capability(room_cfg, eid), resolve_sensor_family(self._hass, eid)
            )
        except Exception:  # noqa: BLE001 — unknown capability = motion class
            return False

    def _quarantined(self, eid: str) -> bool:
        """Fail closed: any error = quarantined (plan §1.3)."""
        try:
            from .camera_stream_health import input_room_quarantined  # noqa: PLC0415

            return bool(input_room_quarantined(self._hass, eid))
        except Exception:  # noqa: BLE001
            return True

    def activity_anchor(self, door: str, inputs: _DoorInputs | None = None) -> datetime | None:
        """Latest of: the door's last change (it became open) and every
        occupancy input's last change. The empty dwell runs from here, so a
        motion event restarts it and a restart cannot shorten it."""
        inputs = inputs or self.door_inputs(door)
        st = self._hass.states.get(door)
        stamps = []
        lc = getattr(st, "last_changed", None)
        if isinstance(lc, datetime):
            stamps.append(lc)
        for eid in inputs.inputs:
            ist = self._hass.states.get(eid)
            ilc = getattr(ist, "last_changed", None)
            if isinstance(ilc, datetime):
                stamps.append(ilc)
        return max(stamps) if stamps else None

    def close_blockers(
        self, door: str, *, now: datetime | None = None, departure: bool = False
    ) -> list[str]:
        """INV-G3 (a)-(e). Empty list = clear to close. Pure state reads.

        ``departure`` (D2 only): a confirmed departure bound to this door
        explains the MANUAL open that stamped the hold-off (the leaver opened
        it), so a ``manual`` hold-off does not block it. Every other gate
        (occupancy, dead / quarantined input, motion-only dwell, vehicle
        clear) still applies, and a non-manual hold-off always blocks.
        """
        now = now or self._now()
        inputs = self.door_inputs(door)
        out: list[str] = []
        for eid in inputs.inputs:
            st = self._hass.states.get(eid)
            if st is None or st.state in _UNKNOWN:
                out.append(f"input_unavailable:{eid}")  # (b) dead holds
                continue
            if self._quarantined(eid):
                out.append(f"input_quarantined:{eid}")  # (b)
                continue
            if st.state == "on":
                out.append(f"occupied:{eid}")  # (a)
                continue
            lc = getattr(st, "last_changed", None)
            if isinstance(lc, datetime) and (now - lc).total_seconds() < GARAGE_CLOSE_CLEAR_S:
                out.append(f"recent:{eid}")  # (a) on within CLEAR_S
        # Amendment 2 prerequisite 2: at least one healthy occupancy input
        # (available, not quarantined). None configured counts as none.
        unhealthy = sum(
            1 for b in out if b.startswith(("input_unavailable:", "input_quarantined:"))
        )
        if not inputs.inputs or unhealthy >= len(inputs.inputs):
            out.append("no_healthy_input")
        for coord in inputs.room_coords:
            try:
                occupied = bool((getattr(coord, "data", None) or {}).get(STATE_OCCUPIED))
            except Exception:  # noqa: BLE001
                occupied = True  # fail closed
            if occupied:
                out.append("room_occupied")  # (a) fused room occupancy
        if not inputs.has_still:  # (c)
            anchor = self.activity_anchor(door, inputs)
            need = self._empty_dwell_s(False)
            if anchor is None or (now - anchor).total_seconds() < need:
                out.append("motion_only_dwell")
        for eid in inputs.vehicle:  # (d)
            st = self._hass.states.get(eid)
            if st is None or st.state in _UNKNOWN:
                continue  # a dead camera leg is not a car; occupancy rules hold
            if st.state == "on":
                out.append(f"vehicle:{eid}")
                continue
            lc = getattr(st, "last_changed", None)
            if isinstance(lc, datetime) and (now - lc).total_seconds() < GARAGE_VEHICLE_CLEAR_S:
                out.append(f"vehicle_recent:{eid}")
        until = self._holdoff_until.get(door)  # (e)
        if until is not None and now < until and not (
            departure and self._holdoff_kind.get(door) == "manual"
        ):
            out.append("holdoff")
        return out

    # ------------------------------------------------------------ helper

    def _platform(self, door: str) -> str | None:
        try:
            ent = self._er_fn().async_get(door)
        except Exception:  # noqa: BLE001
            return None
        return getattr(ent, "platform", None) if ent is not None else None

    def door_health(self, door: str, *, now: datetime | None = None) -> str | None:
        """INV-G6: None = healthy; else the refusal reason."""
        now = now or self._now()
        if self._platform(door) not in GARAGE_DISCRETE_COMMAND_PLATFORMS:
            return "unverified_platform"
        st = self._hass.states.get(door)
        if st is None or st.state in _UNKNOWN:
            return "door_state_unknown"
        if st.state in _TRAVEL:
            lc = getattr(st, "last_changed", None)
            if isinstance(lc, datetime) and (now - lc).total_seconds() > GARAGE_TRAVEL_MAX_S:
                return "door_stuck"
            return None
        if st.state not in ("open", "closed"):
            return "door_state_unknown"
        return None

    async def request_close(
        self, door: str, reason: str, *, alert: bool = False, departure: bool = False
    ) -> str:
        """Public close entry (sweep, lockdown, D1, D2)."""
        return await self._issue_garage_command(
            door, "close_cover", reason, alert=alert, departure=departure
        )

    async def _issue_garage_command(
        self, door: str, service: str, reason: str, *, alert: bool = False,
        departure: bool = False,
    ) -> str:
        """THE URA garage command (plan §4.5): INV-G6, INV-G4, then INV-G3
        (close; skipped only for ``alert``), ledger note, then the call.
        No ``await`` between the last check and the service call."""
        if door not in self._doors:
            return self._decide(door, service, reason, "not_configured")
        if not self._sc_live():
            return self._decide(door, service, reason, "sc_not_running")
        lock = self._locks.setdefault(door, asyncio.Lock())
        if lock.locked():
            return self._decide(door, service, reason, "in_flight")  # INV-G4
        await lock.acquire()
        try:
            now = self._now()
            health = self.door_health(door, now=now)  # INV-G6
            if health is not None:
                self._mark_unhealthy(door, health)
                return self._decide(door, service, reason, health)
            st = self._hass.states.get(door)
            if st.state in _TRAVEL:
                return self._decide(door, service, reason, "in_flight")  # INV-G4
            want = "open" if service == "close_cover" else "closed"
            if st.state != want:
                return self._decide(door, service, reason, f"already_{st.state}")
            last = self._last_cmd.get(door)
            if last is not None and (now - last[1]).total_seconds() < GARAGE_CLOSE_READBACK_S:
                return self._decide(door, service, reason, "readback_window")  # INV-G4
            if service == "close_cover" and not alert:
                blockers = self.close_blockers(
                    door, now=now, departure=departure
                )  # INV-G3
                if blockers:
                    return self._decide(
                        door, service, reason, "blocked", blockers=blockers
                    )
            if getattr(self._sc, "observation_mode", False):
                return self._decide(door, service, reason, OBSERVATION)
            self.note_ura_command(door, service, now, reason)  # seam C4, BEFORE
            self._last_cmd[door] = (service, now)
            try:
                from ..ura_context import ura_write_context  # noqa: PLC0415

                await self._hass.services.async_call(
                    "cover", service, {"entity_id": door},
                    blocking=False, context=ura_write_context(),
                )
            except Exception:  # noqa: BLE001
                _LOGGER.warning(
                    "Garage auto: %s on %s (%s) failed", service, door, reason,
                    exc_info=True,
                )
                return self._decide(door, service, reason, "call_failed")
            if service == "close_cover":
                self._schedule_readback(door)
                if reason != "operator_button":
                    self._announce_close(door, reason)
            return self._decide(door, service, reason, SENT)
        finally:
            lock.release()

    def note_ura_command(self, door: str, service: str, now: datetime, source: str) -> None:
        """Seam C4 attribution ledger: local ring + the calibrator if loaded."""
        self.ledger.append({
            "target": door, "service": service, "at": now.isoformat(), "source": source,
        })
        calibrator = (self._hass.data.get(DOMAIN) or {}).get("decision_calibrator")
        if calibrator is not None:
            try:
                calibrator.note_ura_command(door, service, now, source)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Garage auto: calibrator ledger note failed", exc_info=True)

    def _decide(
        self, door: str, service: str, reason: str, outcome: str,
        *, blockers: list[str] | None = None,
    ) -> str:
        rec = {
            "door": door, "service": service, "reason": reason,
            "outcome": outcome, "at": self._now().isoformat(),
        }
        if blockers:
            rec["blockers"] = list(blockers)
        self.last_decision = rec
        if outcome in (SENT, OBSERVATION):
            _LOGGER.info(
                "Garage auto: %s %s %s (%s)",
                "would" if outcome == OBSERVATION else "sent", service, door, reason,
            )
            self._log_decision(rec)
        else:
            _LOGGER.debug("Garage auto: %s %s refused: %s %s", service, door, outcome,
                          blockers or "")
        return outcome

    def _log_decision(self, rec: dict[str, Any]) -> None:
        decision_logger = getattr(self._sc, "decision_logger", None)
        if decision_logger is None:
            return
        try:
            from .coordinator_diagnostics import DecisionLog  # noqa: PLC0415

            verb = "garage_close" if rec["service"] == "close_cover" else "garage_open"
            if rec["outcome"] == OBSERVATION:
                verb = f"would_{verb}"
            res = decision_logger.log_decision(DecisionLog(
                timestamp=self._now(),
                coordinator_id="security",
                decision_type=f"{verb}_{rec['reason']}",
                scope="house",
                situation_classified=rec["reason"],
                urgency=50,
                confidence=1.0,
                context={"reason": rec["reason"], "door": rec["door"]},
                action={"service": f"cover.{rec['service']}", "entity_id": rec["door"]},
                devices_commanded=[rec["door"]],
            ))
            if asyncio.iscoroutine(res):
                self._spawn(res)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Garage auto: decision log failed", exc_info=True)

    # ----------------------------------------------------- read-back / health

    def _schedule_readback(self, door: str) -> None:
        old = self._readback_unsubs.pop(door, None)
        if old is not None:
            try:
                old()
            except Exception:  # noqa: BLE001
                pass

        @callback
        def _readback(_now: Any = None) -> None:
            self._readback_unsubs.pop(door, None)
            st = self._hass.states.get(door)
            if st is not None and st.state in ("closed", "closing"):
                return
            n = self._close_failures.get(door, 0) + 1
            self._close_failures[door] = n
            if SECURITY_LOCK_RETRY_CAP > 0 and n == SECURITY_LOCK_RETRY_CAP:
                self._page_once(
                    f"close_failed:{door}",
                    f"Garage did not close: {self._friendly(door)}",
                    f"URA asked {self._friendly(door)} to close {n} times and it still "
                    "reads open. URA stopped trying until it is seen closed.",
                    hazard="garage_close_failed",
                    location=f"garage_auto:close_failed:{door}",
                )

        self._readback_unsubs[door] = self._call_later(
            self._hass, GARAGE_CLOSE_READBACK_S, _readback
        )

    _CLOSE_WHY = {
        "empty_garage": "the garage has been empty",
        "departure": "you left",
        "sweep": "the periodic lock check found it open",
        "lockdown": "of a security alert",
    }

    def _announce_close(self, door: str, reason: str) -> None:
        """Amendment 2: every URA automatic close is announced (no button)."""
        nm = (self._hass.data.get(DOMAIN) or {}).get("notification_manager")
        if nm is None:
            return
        from .base import Severity  # noqa: PLC0415

        why = self._CLOSE_WHY.get(reason, reason)
        self._spawn(self._notify(
            nm, Severity.LOW, f"Closing {self._friendly(door)}",
            f"URA is closing {self._friendly(door)} because {why}.",
            "garage_auto_close", f"garage_auto:close:{door}",
        ))

    def _mark_unhealthy(self, door: str, reason: str) -> None:
        self._unhealthy[door] = reason
        self._page_once(
            f"unhealthy:{door}",
            f"URA will not move {self._friendly(door)}",
            {
                "unverified_platform": (
                    f"{self._friendly(door)} is on an integration URA has not "
                    "verified to send a discrete close (a toggle could raise the "
                    "door), so URA will not command it."
                ),
                "door_stuck": (
                    f"{self._friendly(door)} has been opening or closing for too "
                    "long. URA will not command it until it reads open or closed."
                ),
            }.get(reason, (
                f"{self._friendly(door)} does not report a known open/closed "
                "state, so URA will not command it."
            )),
            hazard="garage_door_unhealthy",
            location=f"garage_auto:unhealthy:{door}",
        )

    def _page_once(
        self, key: str, title: str, message: str, *, hazard: str, location: str
    ) -> None:
        """One NM page per key per local day."""
        today = dt_util.as_local(self._now()).date().isoformat()
        if self._nm_sent.get(key) == today:
            return
        self._nm_sent[key] = today
        nm = (self._hass.data.get(DOMAIN) or {}).get("notification_manager")
        if nm is None:
            return
        from .base import Severity  # noqa: PLC0415

        self._spawn(self._notify(nm, Severity.MEDIUM, title, message, hazard, location))

    @staticmethod
    async def _notify(nm, severity, title, message, hazard, location, *, actions=None) -> None:
        try:
            kw = {"companion_actions": actions} if actions else {}
            await nm.async_notify(
                coordinator_id="security", severity=severity, title=title,
                message=message, hazard_type=hazard, location=location, **kw,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Garage auto: NM notify failed", exc_info=True)

    def _friendly(self, eid: str) -> str:
        st = self._hass.states.get(eid)
        name = (getattr(st, "attributes", None) or {}).get("friendly_name") if st else None
        return str(name or eid)

    # ------------------------------------------------------------ listeners

    @callback
    def _on_door_state(self, event: Any) -> None:
        data = event.data
        door = data.get("entity_id")
        new = data.get("new_state")
        old = data.get("old_state")
        if door not in self._doors or new is None:
            return
        now = self._now()
        new_s = new.state
        old_s = getattr(old, "state", None)
        if new_s == "closed":
            self._close_failures.pop(door, None)
            self._depart_pending.pop(door, None)
            self._ask_sent.pop(door, None)
            self._opened_at.pop(door, None)
            if self._unhealthy.get(door) in ("door_stuck", "door_state_unknown"):
                self._unhealthy.pop(door, None)
            return
        if new_s in ("opening", "open") and old_s in ("closed", "closing", None):
            if door not in self._opened_at:
                self._opened_at[door] = now
            last = self._last_cmd.get(door)
            ura = (
                last is not None and last[0] == "open_cover"
                and (now - last[1]).total_seconds() <= GARAGE_URA_ATTRIBUTION_S
            )
            if not ura:
                hold_s = self._manual_holdoff_s()
                if hold_s > 0:
                    self._holdoff_until[door] = now + timedelta(seconds=hold_s)
                    self._holdoff_kind[door] = "manual"

    @callback
    def _on_person_state(self, event: Any) -> None:
        """D2: a ``home -> not_home`` edge starts a hold; a return cancels."""
        data = event.data
        pid = data.get("entity_id")
        new = data.get("new_state")
        old = data.get("old_state")
        if not pid or new is None:
            return
        new_s = new.state
        old_s = getattr(old, "state", None)
        hold = self._depart_hold.get(pid)
        if hold is not None:
            if new_s != "not_home":
                # A blip back inside the hold: the departure never happened.
                self._depart_hold.pop(pid, None)
                try:
                    hold["unsub"]()
                except Exception:  # noqa: BLE001
                    pass
            return
        if old_s != "home" or new_s != "not_home":
            return
        edge_at = self._now()

        @callback
        def _confirm(_now: Any = None) -> None:
            self._depart_hold.pop(pid, None)
            self._confirm_departure(pid, edge_at)

        unsub = self._call_later(self._hass, GARAGE_DEPART_EDGE_HOLD_S, _confirm)
        self._depart_hold[pid] = {"edge_at": edge_at, "unsub": unsub}

    def _confirm_departure(self, pid: str, edge_at: datetime) -> None:
        from ..arrival_edges import stale_source_departure  # noqa: PLC0415

        st = self._hass.states.get(pid)
        if st is None or st.state != "not_home":
            return
        if stale_source_departure(
            self._hass.states.get, pid, GARAGE_DEPART_STALE_SOURCE_S, person_state=st
        ):
            _LOGGER.info("Garage auto: departure of %s ignored (stale source)", pid)
            return
        close_s = self._num(CONF_GARAGE_DEPART_CLOSE_S, GARAGE_DEPART_CLOSE_S)
        if close_s <= 0:
            return  # D2 off
        for door in self._doors:
            opened = self._opened_at.get(door)
            dst = self._hass.states.get(door)
            if opened is None or dst is None or dst.state != "open":
                continue
            age = (edge_at - opened).total_seconds()
            if age < 0 or age > GARAGE_DEPART_BIND_S:
                continue  # not the door this person left by
            self._depart_pending[door] = {
                "person": pid,
                "due": edge_at + timedelta(seconds=close_s),
                "deadline": edge_at + timedelta(seconds=GARAGE_DEPART_BIND_S),
            }
        due_in = max(0.0, close_s - (self._now() - edge_at).total_seconds())

        @callback
        def _due(_now: Any = None) -> None:
            self._spawn(self.async_run_departures())

        old_unsub = self._depart_due_unsubs.pop(pid, None)
        if old_unsub is not None:
            try:
                old_unsub()
            except Exception:  # noqa: BLE001
                pass
        self._depart_due_unsubs[pid] = self._call_later(self._hass, due_in, _due)

    async def async_run_departures(self) -> None:
        """D2: close each bound door whose delay elapsed, once INV-G3 clears
        (a departing car's detection is a wait, retried on the tick until
        the binding deadline)."""
        if not self._sc_live() or not self.auto_close_enabled():
            return
        now = self._now()
        for door, pend in list(self._depart_pending.items()):
            if now > pend["deadline"]:
                self._depart_pending.pop(door, None)
                continue
            if now < pend["due"]:
                continue
            outcome = await self.request_close(door, "departure", departure=True)
            if outcome in (SENT, OBSERVATION) or outcome.startswith("already_"):
                self._depart_pending.pop(door, None)

    # ------------------------------------------------------------------ D1

    @callback
    def _on_tick_cb(self, _now: Any = None) -> None:
        self._spawn(self.async_tick())

    async def async_tick(self) -> None:
        """D1 empty-garage close + the D2 retry, one pass."""
        if not self._sc_live():
            return
        now = self._now()
        for door in self._doors:
            st = self._hass.states.get(door)
            if st is not None and st.state in _TRAVEL:
                if self.door_health(door, now=now) == "door_stuck":
                    self._mark_unhealthy(door, "door_stuck")
        if not getattr(self._sc, "observation_mode", False):
            for door in self._doors:
                self._maybe_ask_close(door, now)
        if not self.auto_close_enabled():
            return
        await self.async_run_departures()
        for door in self._doors:
            await self._maybe_empty_close(door, now)

    async def _maybe_empty_close(self, door: str, now: datetime) -> None:
        st = self._hass.states.get(door)
        if st is None or st.state != "open":
            return
        if (
            SECURITY_LOCK_RETRY_CAP > 0
            and self._close_failures.get(door, 0) >= SECURITY_LOCK_RETRY_CAP
        ):
            return  # stopped trying until the door is seen closed
        inputs = self.door_inputs(door)
        self._page_dead_inputs(inputs, now)
        if self.close_blockers(door, now=now):
            return
        anchor = self.activity_anchor(door, inputs)
        if anchor is None:
            return
        if (now - anchor).total_seconds() < self._empty_dwell_s(inputs.has_still):
            return
        await self.request_close(door, "empty_garage")

    # Blockers that only say "no healthy input" (Amendment 2). Any other
    # blocker (occupied, recent, room occupied, vehicle, hold-off) = no ask.
    _NO_INPUT_BLOCKERS = ("no_healthy_input", "input_unavailable:",
                          "input_quarantined:", "motion_only_dwell")

    def _maybe_ask_close(self, door: str, now: datetime) -> None:
        """Amendment 2: door open >= the motion-only dwell and INV-G3 blocks
        ONLY for lack of a healthy input -> ONE notice per open episode with
        a Close action. Never closes here."""
        st = self._hass.states.get(door)
        lc = getattr(st, "last_changed", None)
        if st is None or st.state != "open" or not isinstance(lc, datetime):
            return
        if (now - lc).total_seconds() < self._empty_dwell_s(False):
            return
        episode = lc.isoformat()
        if self._ask_sent.get(door) == episode:
            return
        blockers = self.close_blockers(door, now=now)
        if "no_healthy_input" not in blockers:
            return
        if any(not b.startswith(self._NO_INPUT_BLOCKERS) for b in blockers):
            return
        self._ask_sent[door] = episode
        minutes = int((now - lc).total_seconds() // 60)
        nm = (self._hass.data.get(DOMAIN) or {}).get("notification_manager")
        if nm is None:
            return
        from .base import Severity  # noqa: PLC0415

        self._spawn(self._notify(
            nm, Severity.MEDIUM,
            f"{self._friendly(door)} open {minutes} min",
            f"{self._friendly(door)} has been open {minutes} min and I can't "
            "confirm the garage is empty (no working occupancy sensor). Tap "
            "Close to close it.",
            "garage_open_unconfirmed", f"garage_auto:ask_close:{door}",
            actions=[{"action": f"{GARAGE_CLOSE_ACTION_PREFIX}{door}", "title": "Close"}],
        ))

    def _page_dead_inputs(self, inputs: _DoorInputs, now: datetime) -> None:
        if self._setup_at is None:
            return
        if (now - self._setup_at).total_seconds() < GARAGE_INPUT_DEAD_GRACE_S:
            return  # boot grace: inputs read unavailable at every restart
        for eid in inputs.inputs:
            st = self._hass.states.get(eid)
            if st is None or st.state in _UNKNOWN:
                self._page_once(
                    f"dead_input:{eid}",
                    "Garage sensor offline",
                    f"{self._friendly(eid)} is offline, so URA will not "
                    "auto-close that garage until it reports again.",
                    hazard="garage_input_dead",
                    location=f"garage_auto:dead_input:{eid}",
                )

    # ------------------------------------------------------------- display

    def snapshot(self) -> dict[str, Any]:
        now = self._now()
        return {
            "garage_auto_close_enabled": self.auto_close_enabled(),
            "garage_auto_holdoff_until": {
                d: t.isoformat() for d, t in self._holdoff_until.items() if t > now
            },
            "garage_auto_unhealthy": dict(self._unhealthy),
            "garage_auto_departure_pending": sorted(self._depart_pending),
            "garage_auto_last_decision": dict(self.last_decision),
            "garage_auto_ledger": list(self.ledger)[-10:],
        }
