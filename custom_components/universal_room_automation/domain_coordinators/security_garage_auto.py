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
``evaluate``), D1 (empty-garage close, :meth:`_on_tick`), D2 (departure
fast-close) and B3 (the daily shut-by close, :meth:`async_run_schedule` /
:meth:`_run_schedule_retries`, ``reason="schedule"``, ``alert=False`` so
INV-G3 holds; independent of the auto-close switch, T4). No other URA code
path closes or opens a garage.

Vehicle evidence is split (garage completion B1): ``garage_vehicle`` =
room-camera legs + in-bay sensors on the cover's device (close safety,
EDGE-only per INV-C6: a parked car never blocks a close; the entry label);
``exterior_vehicle`` = approach-camera legs (operator-designated cameras that
are not any room's camera, INV-C1 relaxed 2026-12-21) and the ONLY vehicle evidence the open score sees.

Every input is resolved through the registries and room config; no entity
name is parsed. Zero configured garages = no listeners, inert.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from datetime import datetime, time as dt_time, timedelta
from typing import Any, Callable

from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later as _ha_call_later,
    async_track_state_change_event as _ha_track_state,
    async_track_time_change as _ha_track_time_change,
    async_track_time_interval as _ha_track_interval,
)
from homeassistant.util import dt as dt_util

from .signals import SIGNAL_SECURITY_ENTITIES_UPDATE
from ..const import (
    CONF_AREA_ID,
    CONF_ENTRY_TYPE,
    CONF_GARAGE_APPROACH_CAMERAS,
    CONF_GARAGE_AUTO_CLOSE_ENABLED,
    CONF_GARAGE_DEPART_CLOSE_S,
    CONF_GARAGE_EMPTY_CLOSE_MIN,
    CONF_GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY,
    CONF_GARAGE_MANUAL_OPEN_HOLDOFF_MIN,
    CONF_GARAGE_SHUT_BY_TIME,
    CONF_MMWAVE_SENSORS,
    CONF_MOTION_SENSORS,
    CONF_OCCUPANCY_SENSORS,
    CONF_ROOM_CAMERAS,
    DEFAULT_GARAGE_AUTO_CLOSE_ENABLED,
    DEFAULT_GARAGE_SHUT_BY_TIME,
    DOMAIN,
    ENTRY_TYPE_ROOM,
    GARAGE_AUTO_TICK_S,
    GARAGE_CLOSE_ACTION_PREFIX,
    GARAGE_CLOSING_DELAY_ENTITY_NAMES,
    GARAGE_CLOSING_DELAY_MAX_S,
    GARAGE_IN_BAY_VEHICLE_ENTITY_NAMES,
    GARAGE_SHUT_BY_ALERT_AFTER_MIN,
    GARAGE_SHUT_BY_RETRY_WINDOW_MIN,
    GARAGE_TRIPWIRE_SWEEP_CLOSES,
    GARAGE_TRIPWIRE_WINDOW_D,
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
    GARAGE_PAIR_EDGE_BEFORE_OPEN_S,
    GARAGE_PAIR_OPEN_BEFORE_EDGE_S,
    GARAGE_MANUAL_OPEN_HOLDOFF_MIN,
    GARAGE_TRAVEL_MAX_S,
    GARAGE_URA_ATTRIBUTION_S,
    GARAGE_VEHICLE_CLEAR_S,
    SECURITY_LOCK_RETRY_CAP,
    STATE_OCCUPIED,
)

_LOGGER = logging.getLogger(__name__)

# GARAGE-SNAPSHOT-PUBLISH-1: every key GarageAutoController.snapshot() /
# AutoOpenController.snapshot() can return. The Security armed-state sensor
# publishes them and lists them as _unrecorded_attributes (display only); a
# test pins snapshot() keys against these sets so they cannot drift.
AUTO_OPEN_SNAPSHOT_KEYS = frozenset({
    "garage_auto_open_enabled", "garage_auto_open_persons",
    "garage_auto_open_store_ok", "garage_auto_open_last",
    "garage_auto_open_prompted", "garage_auto_open_bindings",
    "garage_auto_open_threshold_source", "garage_auto_open_leads",
    "garage_auto_open_setup",
})
GARAGE_AUTO_SNAPSHOT_KEYS = frozenset({
    "garage_auto_close_enabled", "garage_auto_holdoff_until",
    "garage_auto_unhealthy", "garage_auto_departure_pending",
    "garage_auto_last_decision", "garage_auto_ledger",
    "garage_auto_vehicle_sources", "arrival_exterior_vehicle_sources",
    "garage_auto_rejected_approach_cameras",
    "garage_auto_approach_cameras_in_garage_area",
    "garage_shut_by_time", "garage_shut_by_last_run",
    "garage_shut_by_last_outcome", "garage_shut_by_pending",
    "garage_auto_car_sources", "garage_auto_car_episode",
    "garage_auto_car_last_gone", "garage_auto_car_xcheck",
    "garage_auto_departure_sources",
}) | AUTO_OPEN_SNAPSHOT_KEYS

# Full service ids for the decision log (a closed set of HA cover services; a
# service name, not an entity id).
_COVER_SERVICE_IDS = {"open_cover": "cover.open_cover", "close_cover": "cover.close_cover"}

_UNKNOWN = frozenset({"unknown", "unavailable"})
_TRAVEL = frozenset({"opening", "closing"})

# Car-count build (PLANNING_garage_car_count.md rev 2 + §5a + Build
# corrections): the moving-car signal of the in-garage Frigate camera.
from ..const import (  # noqa: E402
    CONF_GARAGE_CAR_CAMERAS,
    GARAGE_CAR_ACTIVE_BLOCK_MAX_S,
    GARAGE_CAR_ARRIVAL_EDGE_S,
    GARAGE_CAR_CROSS_SLACK_S,
    GARAGE_CAR_DEPART_ENABLED,
    GARAGE_CAR_GONE_HOLD_S,
    GARAGE_CAR_HOLDOFF_GRACE_S,
    GARAGE_CAR_SILENT_MIN_OPENS,
    GARAGE_CAR_SILENT_WINDOW_D,
    GARAGE_CAR_WAIVER_TAIL_S,
    GARAGE_CAR_XCHECK_DISAGREE_PAGE_N,
    GARAGE_CAR_SEEN_HOLD_S,
    GARAGE_TWIN_PLATFORM,
    GARAGE_TWIN_VEHICLE_BINARY_KEY,
    GARAGE_TWIN_VEHICLE_SWITCH_KEY,
    GARAGE_DEPART_RETRY_S,
    GARAGE_OPEN_REVERSAL_WINDOW_S,
)
from ..garage_car_cameras import CarSources, derive_car_cameras  # noqa: E402

# Outcomes of _issue_garage_command (also the ledger / diag vocabulary).
SENT = "sent"
OBSERVATION = "observation"


SCHEDULE_STORE_KEY = f"{DOMAIN}.garage_auto_schedule"


def parse_shut_by(value: Any) -> dt_time | None:
    """``"HH:MM"`` / ``"HH:MM:SS"`` (HA's TimeSelector and TimeEntity both
    emit the 3-part form) -> ``time``; blank / unparsable = None (no timer)."""
    if not isinstance(value, str) or not value.strip():
        return None
    parts = value.strip().split(":")
    if len(parts) not in (2, 3):
        return None
    try:
        hh, mm = int(parts[0]), int(parts[1])
        ss = int(parts[2]) if len(parts) == 3 else 0
    except (TypeError, ValueError):
        return None
    if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
        return None
    return dt_time(hour=hh, minute=mm, second=ss)


class _DoorInputs:
    """Resolved occupancy / vehicle inputs of one door's garage room(s).

    ``garage_vehicle``: interior sources (room-camera vehicle legs + in-bay
    sensors on the cover's device) -> close safety (edge-only) + entry
    label. ``exterior_vehicle``: approach-camera legs -> the open score only
    (INV-C1). ``rejected_cameras``: approach cameras dropped as interior /
    non-perimeter (diag)."""

    __slots__ = ("inputs", "still", "room_coords", "garage_vehicle",
                 "exterior_vehicle", "rejected_cameras", "resolved_at", "car")

    def __init__(self) -> None:
        self.inputs: list[str] = []
        self.still: set[str] = set()
        self.room_coords: list[Any] = []
        self.garage_vehicle: list[str] = []
        self.exterior_vehicle: list[str] = []
        self.rejected_cameras: dict[str, str] = {}
        self.resolved_at: datetime | None = None
        # Car-count build: the door's car cameras + their Frigate counts.
        self.car: CarSources = CarSources()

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
        device_entities: Callable[[str], list[Any]] | None = None,
        auto_open_store: Any = None,
        camera_devices: Callable[[list[str]], set[str]] | None = None,
        track_time_change: Callable[..., Any] | None = None,
        schedule_store: Any = None,
        as_local: Callable[[datetime], datetime] | None = None,
    ) -> None:
        self._hass = hass
        self._sc = sc
        self._now = now or dt_util.utcnow
        call_later = call_later or _ha_call_later
        track_state = track_state or _ha_track_state
        track_interval = track_interval or _ha_track_interval
        self._call_later = call_later
        self._track_state = track_state
        self._track_interval = track_interval
        self._track_time_change = track_time_change or _ha_track_time_change
        self._as_local = as_local or dt_util.as_local
        self._er_fn = entity_registry or self._default_er
        self._dr_fn = device_registry or self._default_dr
        self._camera_legs_fn = camera_legs or self._default_camera_legs
        self._camera_devices_fn = camera_devices or self._default_camera_devices
        self._device_entities_fn = device_entities or self._default_device_entities
        self._auto_open_store = auto_open_store
        # B3 shut-by schedule: Store + armed time + per-door retry state.
        self._schedule_store = schedule_store
        self._schedule_state: dict[str, Any] = {
            "last_run_local_date": None, "last_run_outcome": None,
            "alerted_local_date": {}, "silent_paged_local_date": None,
            "armed_time": None,
        }
        self._schedule_store_ok = False
        self._schedule_unsub: Any = None
        self._schedule_armed: dt_time | None = None
        # door -> {"deadline": datetime, "since": datetime}
        self._schedule_pending: dict[str, dict[str, Any]] = {}
        # D1 trip-wire: (reason, at) of every SENT close.
        self._sent_closes: deque = deque(maxlen=500)
        # D4: stamped by every lockdown close request (INV-G2 block window).
        self.last_lockdown_at: datetime | None = None
        # D4 consumer (AutoOpenController), built in async_setup.
        self.auto_open: Any = None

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
        # Review M1 (2026-12-21): designated approach cameras that sit in a
        # garage door's registry area (accepted; diag + one WARNING each).
        self._approach_in_garage_area: dict[str, list[str]] = {}
        self._garage_area_warned: set[str] = set()
        # D2: person -> {"edge_at": datetime, "unsub": callable}
        self._depart_hold: dict[str, dict[str, Any]] = {}
        # D2: door -> {"deadline": datetime, "due": datetime, "person": str}
        self._depart_pending: dict[str, dict[str, Any]] = {}
        self._readback_unsubs: dict[str, Any] = {}
        # Amendment 2: door -> open-episode key (the door's open stamp) for
        # which the "can't confirm empty" notice was already sent.
        self._ask_sent: dict[str, str] = {}
        self._depart_due_unsubs: dict[str, Any] = {}
        # Car-count build: door -> live moving-car episode (RAM, live edges
        # only); (door, ended_at, seen) of ended episodes for the trip-wire.
        self._car_ep: dict[str, dict[str, Any]] = {}
        self._car_ep_log: deque = deque(maxlen=200)
        self._car_last: dict[str, dict[str, Any]] = {}  # last gone, diagnostics
        self._xcheck_disagree_total: dict[str, int] = {}  # diagnostics counter
        # B-M2: door -> unsub of the ONE pending lockdown-close retry.
        self._lockdown_retry_unsubs: dict[str, Any] = {}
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

    def _default_device_entities(self, device_id: str) -> list[Any]:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

        return list(er.async_entries_for_device(
            self._er_fn(), device_id, include_disabled_entities=False
        ))

    def closing_delay_s(self, door: str) -> float:
        """Review fix (b): the opener's own pre-close "Closing Delay" (s),
        resolved through the door's registry DEVICE: a ``number`` entity on
        that device whose integration-declared ``original_name`` is in
        GARAGE_CLOSING_DELAY_ENTITY_NAMES. None found / unreadable = 0."""
        try:
            ent = self._er_fn().async_get(door)
            did = getattr(ent, "device_id", None) if ent is not None else None
            if not did:
                return 0.0
            for sib in self._device_entities_fn(did):
                eid = getattr(sib, "entity_id", "") or ""
                if getattr(sib, "domain", eid.split(".", 1)[0]) != "number":
                    continue
                name = str(getattr(sib, "original_name", None) or "").strip().lower()
                if name not in GARAGE_CLOSING_DELAY_ENTITY_NAMES:
                    continue
                st = self._hass.states.get(eid)
                try:
                    val = float(getattr(st, "state", None))
                except (TypeError, ValueError):
                    continue
                if val != val or val < 0:  # NaN / negative
                    continue
                return min(val, float(GARAGE_CLOSING_DELAY_MAX_S))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Garage auto: closing delay lookup failed", exc_info=True)
        return 0.0

    def readback_s(self, door: str) -> float:
        """INV-G4 window / read-back delay for ``door``."""
        return float(GARAGE_CLOSE_READBACK_S) + self.closing_delay_s(door)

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

    def _twin_health(self) -> Any:
        return (self._hass.data.get(DOMAIN) or {}).get("camera_twin_health")

    def _car_twins(self, car: CarSources) -> tuple[set[str], set[str]]:
        """(car camera devices, their twin devices) from the CameraTwinHealth
        owner's map. No owner / rule off / not in the map = no twins."""
        own = set(car.devices)
        th = self._twin_health()
        twins: set[str] = set()
        if th is None:
            return own, twins
        for dev in own:
            try:
                if th.in_map(dev):
                    twins |= set(th.group_for(dev))
            except Exception:  # noqa: BLE001
                continue
        return own, twins - own

    def _twin_entities(self, twins: set[str], domain: str, key: str) -> list[str]:
        """Entities on the twin devices of ``domain`` whose integration
        ``translation_key`` is ``key`` (registry field, A-3)."""
        out: list[str] = []
        for dev in sorted(twins):
            for sib in self._device_entities_fn(dev) or []:
                eid = getattr(sib, "entity_id", "") or ""
                if getattr(sib, "domain", eid.split(".", 1)[0]) != domain:
                    continue
                if getattr(sib, "platform", None) != GARAGE_TWIN_PLATFORM:
                    continue
                if getattr(sib, "translation_key", None) == key:
                    out.append(eid)
        return sorted(out)

    def _twin_vehicle_legs(self, twins: set[str]) -> list[str]:
        """The twins' Protect ``vehicle_detected`` binary sensors."""
        return self._twin_entities(twins, "binary_sensor", GARAGE_TWIN_VEHICLE_BINARY_KEY)

    def _twin_vehicle_off(self, twins: set[str]) -> bool:
        """Rule 5: the twin's ``detections_vehicle`` switch reads off."""
        for eid in self._twin_entities(twins, "switch", GARAGE_TWIN_VEHICLE_SWITCH_KEY):
            st = self._hass.states.get(eid)
            if st is not None and st.state == "off":
                return True
        return False

    def _default_camera_devices(self, cams: list[str]) -> set[str]:
        """Registry DEVICE ids every listed camera resolves to, including its
        sibling sources (a Frigate `_2` twin and its Protect camera are ONE
        physical camera): the sibling-matching basis of INV-C1."""
        from ..camera_resolver import CameraResolver  # noqa: PLC0415

        resolver = CameraResolver(
            self._er_fn(), self._dr_fn(), state_getter=self._hass.states.get
        )
        out: set[str] = set()
        for fusion in resolver.resolve_operator_declaration(list(cams)):
            out.update(s.device_id for s in fusion.sources if s.device_id)
        for cam in cams:
            did = resolver.resolve_entity_to_device_id(cam)
            if did:
                out.add(did)
        return out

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
        try:
            ao = AutoOpenController(self, store=self._auto_open_store)
            await ao.async_setup()
            self.auto_open = ao
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Garage auto-open setup failed; no URA opens", exc_info=True)
            self.auto_open = None
        await self._async_setup_schedule(now)

    async def async_teardown(self) -> None:
        self._torn_down = True
        if self.auto_open is not None:
            try:
                await self.auto_open.async_teardown()
            except Exception:  # noqa: BLE001
                pass
        if self._schedule_unsub is not None:
            try:
                self._schedule_unsub()
            except Exception:  # noqa: BLE001
                pass
            self._schedule_unsub = None
        self._schedule_armed = None
        self._schedule_pending.clear()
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
        for door in list(self._car_ep):
            self._car_end(door, None, "teardown")
        for unsub in [*self._readback_unsubs.values(), *self._depart_due_unsubs.values(),
                      *self._lockdown_retry_unsubs.values()]:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                pass
        self._readback_unsubs.clear()
        self._depart_due_unsubs.clear()
        self._lockdown_retry_unsubs.clear()
        for task in list(self._tasks):
            task.cancel()
        self._tasks.clear()

    def now(self) -> datetime:
        """Public clock for the auto-open controller (person-layer R1: no
        cross-object private access)."""
        return self._now()

    def spawn(self, coro: Any) -> None:
        """Public tracked-task spawn for the auto-open controller."""
        self._spawn(coro)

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
        incomplete = False
        area = self._door_area(door)
        try:
            entries = list(self._hass.config_entries.async_entries(DOMAIN))
        except Exception:  # noqa: BLE001
            entries = []
        if area:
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
                else:
                    incomplete = True  # room not set up yet: do not cache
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
                res.garage_vehicle = list(vehicle)
        # B1a: in-bay vehicle sensors on the cover's own registry device
        # (ratgdo laser), by integration-declared original_name. Garage
        # vehicle only: never occupancy, never the score.
        for eid in self._in_bay_vehicle_entities(door):
            if eid not in res.garage_vehicle:
                res.garage_vehicle.append(eid)
        # B1b (INV-C1, relaxed 2026-12-21): exterior = the door's
        # operator-designated approach cameras, minus any room's camera
        # (after sibling matching). Area and perimeter list do not gate.
        res.car = self._car_sources(door, area)
        res.exterior_vehicle, res.rejected_cameras = self._exterior_vehicle_legs(
            door, entries, car_devices=res.car.devices,
        )
        if incomplete and not getattr(self._hass, "is_running", False):
            # Review MED-1: during boot a matched garage room may not have its
            # coordinator yet; an uncached result re-resolves on the next call.
            # Once HA is running a missing coordinator is a failed/disabled
            # room, cached as before (otherwise it would re-resolve per call).
            self._inputs_cache.pop(door, None)
            return res
        self._inputs_cache[door] = res
        return res

    def _in_bay_vehicle_entities(self, door: str) -> list[str]:
        try:
            ent = self._er_fn().async_get(door)
            did = getattr(ent, "device_id", None) if ent is not None else None
            if not did:
                return []
            out: list[str] = []
            for sib in self._device_entities_fn(did):
                eid = getattr(sib, "entity_id", "") or ""
                if getattr(sib, "domain", eid.split(".", 1)[0]) != "binary_sensor":
                    continue
                name = str(getattr(sib, "original_name", None) or "").strip().lower()
                if name in GARAGE_IN_BAY_VEHICLE_ENTITY_NAMES and eid:
                    out.append(eid)
            return out
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Garage auto: in-bay lookup failed for %s", door, exc_info=True)
            return []

    def approach_cameras(self, door: str) -> list[str]:
        """``CONF_GARAGE_APPROACH_CAMERAS[door]`` (rung 2), as a list."""
        raw = self._cfg().get(CONF_GARAGE_APPROACH_CAMERAS) or {}
        if not isinstance(raw, dict):
            return []
        cams = raw.get(door) or []
        if isinstance(cams, str):
            cams = [cams]
        return [c for c in cams if isinstance(c, str) and c]

    def _exterior_vehicle_legs(
        self, door: str, entries: list[Any], *, car_devices: set[str] | None = None,
    ) -> tuple[list[str], dict[str, str]]:
        cams = self.approach_cameras(door)
        if not cams:
            return [], {}
        room_cams: list[str] = []
        for entry in entries:
            cfg = {**(entry.data or {}), **(entry.options or {})}
            if cfg.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_ROOM:
                continue
            raw = cfg.get(CONF_ROOM_CAMERAS) or []
            if isinstance(raw, str):
                raw = [raw]
            room_cams.extend(c for c in raw if isinstance(c, str) and c)
        try:
            interior_devs = self._camera_devices_fn(sorted(set(room_cams))) if room_cams else set()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Garage auto: camera device resolution failed", exc_info=True)
            return [], {c: "resolver_error" for c in cams}
        # Review L1: the INV-C1 clause "no entity on a configured garage
        # cover's registry device" - the door's own device never counts.
        cover_dev = None
        try:
            ent = self._er_fn().async_get(door)
            cover_dev = getattr(ent, "device_id", None) if ent is not None else None
        except Exception:  # noqa: BLE001
            cover_dev = None
        garage_areas = {a for a in (self._door_area(d) for d in self._doors) if a}
        in_garage_area: list[str] = []
        # Operator 2026-12-21 (INV-C1 relaxed): the operator's designation
        # is the authority on what a camera sees. Registry area and the
        # perimeter list no longer gate; only a room camera is refused.
        accepted: list[str] = []
        rejected: dict[str, str] = {}
        for cam in cams:
            try:
                devs = self._camera_devices_fn([cam])
            except Exception:  # noqa: BLE001
                devs = set()
            reason = None
            if not devs:
                reason = "unresolved"
            elif devs & interior_devs:
                reason = "room_camera"  # incl. a `_2` twin of a room's camera
            elif cover_dev and cover_dev in devs:
                reason = "cover_device"
            elif car_devices and devs & car_devices:
                reason = "car_camera"  # INV-C1: an in-garage car camera
            if reason is not None:
                rejected[cam] = reason
                # Once per (door, camera, reason): the tick warm-up re-resolves
                # every TTL and must not repeat the warning.
                key = f"{door}|{cam}|{reason}"
                if key in self._garage_area_warned:
                    continue
                self._garage_area_warned.add(key)
                _LOGGER.warning(
                    "Garage auto: approach camera %s for %s dropped (%s); a room "
                    "camera never feeds the open score", cam, door, reason,
                )
                continue
            accepted.append(cam)
            try:
                from ..camera_resolver import resolve_area_id_for_entity  # noqa: PLC0415

                cam_area = resolve_area_id_for_entity(self._er_fn(), self._dr_fn(), cam)
            except Exception:  # noqa: BLE001
                cam_area = None
            if cam_area and cam_area in garage_areas:
                in_garage_area.append(cam)
                if cam not in self._garage_area_warned:
                    self._garage_area_warned.add(cam)
                    _LOGGER.warning(
                        "Garage auto: camera %s is in a garage area; if it is inside the "
                        "garage, a parked car will boost every arrival", cam,
                    )
        if in_garage_area:
            self._approach_in_garage_area[door] = in_garage_area
        else:
            self._approach_in_garage_area.pop(door, None)
        if not accepted:
            return [], rejected
        try:
            _person, vehicle = self._camera_legs_fn(sorted(set(accepted)))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Garage auto: exterior legs failed", exc_info=True)
            vehicle = []
        return list(vehicle), rejected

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
        self, door: str, *, now: datetime | None = None, departure: bool = False,
        no_entry: bool = False,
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
        for eid in inputs.garage_vehicle:  # (d) INV-C6: EDGE-only
            st = self._hass.states.get(eid)
            if st is None or st.state in _UNKNOWN:
                continue  # a dead camera leg is not a car; occupancy rules hold
            # A car MOVING in the door path shows as a state change (on or
            # off) within GARAGE_VEHICLE_CLEAR_S. A steady `on` is a PARKED
            # car (ratgdo laser, a camera seeing the parked car) and never
            # blocks; the opener photo-eye is the last line.
            lc = getattr(st, "last_changed", None)
            if isinstance(lc, datetime) and (now - lc).total_seconds() < GARAGE_VEHICLE_CLEAR_S:
                out.append(f"vehicle_edge:{eid}")
        for eid in inputs.car.car_active:  # D1 moving car, capped (INV-MC c)
            val = self._car_value(eid)
            if val is None or val <= 0:
                continue
            lc = getattr(self._hass.states.get(eid), "last_changed", None)
            if isinstance(lc, datetime) and (
                (now - lc).total_seconds() < GARAGE_CAR_ACTIVE_BLOCK_MAX_S
            ):
                out.append(f"car_moving:{eid}")
        until = self._holdoff_until.get(door)  # (e)
        kind = self._holdoff_kind.get(door)
        if until is not None and now < until and not (
            (departure and kind == "manual") or (no_entry and kind == "auto_open")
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
        self, door: str, reason: str, *, alert: bool = False, departure: bool = False,
        no_entry: bool = False, _retry: bool = False,
    ) -> str:
        """Public close entry (sweep, lockdown, D1, D2, D4 no-entry)."""
        if reason == "lockdown":
            self.last_lockdown_at = self._now()
        outcome = await self._issue_garage_command(
            door, "close_cover", reason, alert=alert, departure=departure,
            no_entry=no_entry,
        )
        if (
            reason == "lockdown" and not _retry
            and outcome in ("in_flight", "readback_window")
        ):
            self._schedule_lockdown_retry(door, alert)
        return outcome

    def _schedule_lockdown_retry(self, door: str, alert: bool) -> None:
        """B-M2: a lockdown close refused only because a command is in
        flight gets ONE retry after the read-back window, through the same
        helper (never a direct call). Teardown cancels it."""
        if self._torn_down:
            return
        old = self._lockdown_retry_unsubs.pop(door, None)
        if old is not None:
            try:
                old()
            except Exception:  # noqa: BLE001
                pass

        @callback
        def _retry(_now: Any = None) -> None:
            self._lockdown_retry_unsubs.pop(door, None)
            if self._torn_down:
                return
            self._spawn(self.request_close(door, "lockdown", alert=alert, _retry=True))

        self._lockdown_retry_unsubs[door] = self._call_later(
            self._hass, self.readback_s(door), _retry
        )

    async def _issue_garage_command(
        self, door: str, service: str, reason: str, *, alert: bool = False,
        departure: bool = False, no_entry: bool = False,
        open_check: Callable[[], list[str]] | None = None,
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
            if last is not None and (now - last[1]).total_seconds() < self.readback_s(door):
                return self._decide(door, service, reason, "readback_window")  # INV-G4
            if service == "open_cover":
                # INV-G2: the consumer's gates, re-checked after the last await.
                blockers = open_check() if open_check is not None else ["no_open_gate"]
                if blockers:
                    return self._decide(door, service, reason, "blocked", blockers=blockers)
            if service == "close_cover" and not alert:
                blockers = self.close_blockers(
                    door, now=now, departure=departure, no_entry=no_entry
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
                self.drop_ura_command(door, service, now)  # D-L1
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

    def drop_ura_command(self, door: str, service: str, now: datetime) -> None:
        """D-L1: the call raised, so the door never moved: forget the note
        (local ring + calibrator) so a human change is not booked as URA's."""
        stamp = now.isoformat()
        for rec in reversed(self.ledger):
            if (rec["target"], rec["service"], rec["at"]) == (door, service, stamp):
                self.ledger.remove(rec)
                break
        calibrator = (self._hass.data.get(DOMAIN) or {}).get("decision_calibrator")
        if calibrator is not None:
            try:
                calibrator.drop_ura_command(door, service, now)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Garage auto: calibrator ledger drop failed", exc_info=True)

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
        if outcome == SENT and service == "close_cover":
            self._sent_closes.append((reason, self._now()))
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
                action={"service": _COVER_SERVICE_IDS.get(rec["service"], rec["service"]),
                        "entity_id": rec["door"]},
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
            if (
                SECURITY_LOCK_RETRY_CAP > 0 and n == SECURITY_LOCK_RETRY_CAP
                and not self._schedule_alerted_today(door, self._now())
            ):
                self._page_once(
                    f"close_failed:{door}",
                    f"Garage did not close: {self._friendly(door)}",
                    f"URA asked {self._friendly(door)} to close {n} times and it still "
                    "reads open. URA stopped trying until it is seen closed.",
                    hazard="garage_close_failed",
                    location=f"garage_auto:close_failed:{door}",
                )

        self._readback_unsubs[door] = self._call_later(
            self._hass, self.readback_s(door), _readback
        )

    _CLOSE_WHY = {
        "empty_garage": "the garage has been empty",
        "departure": "you left",
        "sweep": "the periodic lock check found it open",
        "lockdown": "of a security alert",
        "no_entry": "nobody came in after URA opened it",
        "schedule": "it is the daily close time",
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

    @staticmethod
    def person_name(person: str) -> str:
        """Display name for a person through the one person-id rule
        (person_ids.display_of), not a raw person-state read (layer R3)."""
        from ..person_ids import display_of  # noqa: PLC0415

        return display_of(person) or str(person)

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
            self._cancel_car_timer(door)
            self._car_end(door, now, "closed")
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
                if self.auto_open is not None:
                    self.auto_open.note_manual_open(door, now)
            if old_s in ("closed", "closing"):
                try:  # B-4: never costs the hold-off stamp
                    self._car_start(door, now, ura)  # live edge only (never boot)
                except Exception:  # noqa: BLE001
                    _LOGGER.warning("Garage auto: car episode start failed for %s", door,
                                    exc_info=True)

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
        from ..arrival_edges import (  # noqa: PLC0415
            is_arrival_edge, is_away_reading, is_departure_edge,
        )
        # ICLOUD3-STATZONE-PRESENCE-AUDIT-1 D4 (review A-1): only a real
        # arrival (not_home / named zone -> home) is a home edge; an
        # unknown / unavailable -> home restore is not.
        if is_arrival_edge(old_s, new_s) and self.auto_open is not None:
            self.auto_open.note_home_edge(pid, self._now())

        hold = self._depart_hold.get(pid)
        if hold is not None:
            # ICLOUD3-STATZONE-PRESENCE-AUDIT-1 D4: a named zone is away, so
            # `not_home -> <zone>` keeps the hold; home / unknown cancel.
            if not is_away_reading(new_s):
                # A blip back inside the hold: the departure never happened.
                self._depart_hold.pop(pid, None)
                try:
                    hold["unsub"]()
                except Exception:  # noqa: BLE001
                    pass
            return
        # D4: `home -> not_home` or `home -> <named zone>` starts the hold.
        if not is_departure_edge(old_s, new_s):
            return
        edge_at = self._now()

        @callback
        def _confirm(_now: Any = None) -> None:
            self._depart_hold.pop(pid, None)
            self._confirm_departure(pid, edge_at)

        unsub = self._call_later(self._hass, GARAGE_DEPART_EDGE_HOLD_S, _confirm)
        self._depart_hold[pid] = {"edge_at": edge_at, "unsub": unsub}

    def _confirm_departure(self, pid: str, edge_at: datetime) -> None:
        from ..arrival_edges import (  # noqa: PLC0415
            is_away_reading, stale_source_departure,
        )

        st = self._hass.states.get(pid)
        # D4: still away (not_home or a named zone) at confirm time.
        if st is None or not is_away_reading(st.state):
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
            due = edge_at + timedelta(seconds=close_s)
            self._merge_pending(door, {
                "person": pid, "persons": {pid}, "sources": {"phone"},
                "due": due, "car_waive": False,
                # MEDIUM-2: never before due + retry (byte-identical at
                # defaults: 60 + 300 < 600).
                "deadline": max(
                    edge_at + timedelta(seconds=GARAGE_DEPART_BIND_S),
                    due + timedelta(seconds=GARAGE_DEPART_RETRY_S),
                ),
            })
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
            sources = set(pend.get("sources") or {"phone"})
            # A phone departure keeps today's manual waiver; a car-only one
            # needs the car camera's corroboration (Build correction 1).
            waive = "phone" in sources or bool(pend.get("car_waive"))
            # A-1/D-M2: any binding the car touched checks the car camera.
            if "car" in sources and (
                self._car_person_present(door) or self._car_moving_unknown(door)
            ):
                continue  # INV-MC (b): a person on the car camera; retry on tick
            outcome = await self.request_close(door, "departure", departure=waive)
            if self.last_decision.get("door") == door:
                self.last_decision["sources"] = sorted(sources)
            if outcome in (SENT, OBSERVATION) or outcome.startswith("already_"):
                self._depart_pending.pop(door, None)

    # --------------------------------------------- car-count build (D1 / D2)

    def car_override(self, door: str) -> list[str]:
        """``CONF_GARAGE_CAR_CAMERAS[door]`` (rung 2 override), as a list."""
        raw = self._cfg().get(CONF_GARAGE_CAR_CAMERAS) or {}
        if not isinstance(raw, dict):
            return []
        cams = raw.get(door) or []
        if isinstance(cams, str):
            cams = [cams]
        return [c for c in cams if isinstance(c, str) and c]

    def _car_sources(self, door: str, area: str | None) -> CarSources:
        """§5a: the door's car cameras through the registries. Approach
        cameras are removed by PHYSICAL camera (the sibling-matched device
        set of ``_camera_devices_fn``, Build correction 2), never by id."""
        try:
            er = self._er_fn()
            approach = self.approach_cameras(door)
            try:
                approach_devs = set(self._camera_devices_fn(sorted(set(approach)))) if approach else set()
            except Exception:  # noqa: BLE001
                approach_devs = set()
            entities = getattr(er, "entities", None)
            all_entities = list(entities.values()) if hasattr(entities, "values") else []

            def _area(eid: str) -> str | None:
                from ..camera_resolver import resolve_area_id_for_entity  # noqa: PLC0415

                return resolve_area_id_for_entity(er, self._dr_fn(), eid)

            return derive_car_cameras(
                door_area=area, override=self.car_override(door),
                approach_designated=bool(approach), approach_devices=approach_devs,
                all_entities=all_entities, entity=er.async_get,
                device_entities=self._device_entities_fn, area_of=_area,
            )
        except Exception:  # noqa: BLE001 — no car signal, never a crash
            _LOGGER.debug("Garage auto: car camera derivation failed for %s", door,
                          exc_info=True)
            out = CarSources()
            out.health.append("derivation failed")
            return out

    def _car_value(self, eid: str) -> float | None:
        """Numeric state of a count sensor; None = unknown / unavailable /
        missing / not a number."""
        st = self._hass.states.get(eid)
        if st is None or st.state in _UNKNOWN:
            return None
        try:
            val = float(st.state)
        except (TypeError, ValueError):
            return None
        return None if val != val else val

    def _car_moving_unknown(self, door: str) -> bool:
        """A-4 (scoped to car-sourced closes only): an unreadable moving
        count holds a close the car binding asked for. Pre-existing closes
        never read it, so a Frigate outage cannot hold them open."""
        return any(self._car_value(e) is None
                   for e in self.door_inputs(door).car.car_active)

    def _car_person_present(self, door: str) -> bool:
        """A person on (or an unreadable person count of) the door's car
        camera. True blocks a car-only departure close (INV-MC b)."""
        for eid in self.door_inputs(door).car.person_total:
            val = self._car_value(eid)
            if val is None or val > 0:
                return True
        return False

    def _car_start(self, door: str, now: datetime, ura: bool) -> None:
        """A live door edge closed -> open starts the door's episode."""
        self._car_end(door, now, "restart")
        car = self.door_inputs(door).car
        sensors = [*car.car_total, *car.car_active]
        if not car.car_total:
            return
        persons = list(car.person_total)
        own, twins = self._car_twins(car)
        th = self._twin_health()
        if th is not None and own and all(th.device_lost(d, now) for d in own):
            return  # Rule 3: Frigate down, the car path does nothing
        cross = self._twin_vehicle_legs(twins)
        ep: dict[str, Any] = {
            "cross": cross, "cross_hits": [], "path": None, "twins": twins,
            "started": now, "ura_open": ura, "sensors": sensors, "persons": persons,
            "totals": list(car.car_total),
            "baseline": {e: self._car_value(e) for e in sensors},
            "seen_at": None, "seen_dir": None, "drop_at": None, "gone_at": None,
            "cand_at": None, "cand_dir": None, "seen_timer": None,
            "post_gone": False,
            "person_hit": False, "person_unknown": False, "car_waive": None,
            "unsub": None, "timer": None,
        }
        self._car_ep[door] = ep

        @callback
        def _on_car(event: Any) -> None:
            self._on_car_state(door, ep, event)

        ep["unsub"] = self._track_state(
            self._hass, sorted({*sensors, *persons, *cross}), _on_car
        )

    def _car_end(self, door: str, now: datetime | None, why: str) -> None:
        ep = self._car_ep.pop(door, None)
        if ep is None:
            return
        for key in ("unsub", "timer", "seen_timer"):
            fn = ep.get(key)
            if fn is not None:
                try:
                    fn()
                except Exception:  # noqa: BLE001
                    pass
        if now is not None and why != "restart" and not ep.get("post_gone"):
            self._car_log_open(door, now, ep.get("seen_at") is not None)

    def _car_log_open(self, door: str, at: datetime, seen: bool) -> None:
        """B-2: the trip-wire's open log, persisted in the schedule store."""
        self._car_ep_log.append((door, at, seen))
        cutoff = at - timedelta(days=GARAGE_CAR_SILENT_WINDOW_D)
        self._schedule_state["car_open_log"] = [
            [d, t.isoformat(), s] for d, t, s in self._car_ep_log if t >= cutoff
        ]
        self._save_schedule()

    def _car_cancel_drop(self, ep: dict[str, Any]) -> None:
        ep["drop_at"] = None
        fn = ep.get("timer")
        ep["timer"] = None
        if fn is not None:
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass

    def _car_cancel_cand(self, ep: dict[str, Any]) -> None:
        ep["cand_at"] = ep["cand_dir"] = None
        fn = ep.get("seen_timer")
        ep["seen_timer"] = None
        if fn is not None:
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass

    def _car_person_mark(self, ep: dict[str, Any], eid: str) -> None:
        val = self._car_value(eid)
        if val is None:
            ep["person_unknown"] = True
        elif val > 0:
            ep["person_hit"] = True

    def _car_total_dir(self, ep: dict[str, Any]) -> str | None:
        """'rise' / 'fall' of the TOTAL car counts against their baseline
        (any total above = rise; else any below = fall); None = at baseline
        or unreadable."""
        rise = fall = False
        for e in ep["totals"]:
            base = ep["baseline"].get(e)
            val = self._car_value(e)
            if base is None or val is None:
                return None
            rise |= val > base
            fall |= val < base
        return "rise" if rise else "fall" if fall else None

    def _on_car_state(self, door: str, ep: dict[str, Any], event: Any) -> None:
        if self._car_ep.get(door) is not ep:
            return
        eid = (event.data or {}).get("entity_id")
        now = self._now()
        if eid in ep["cross"]:
            st = self._hass.states.get(eid)
            if st is not None and st.state == "on":
                ep["cross_hits"].append(now)
            return
        if eid in ep["persons"]:
            drop = ep["drop_at"]
            if drop is None or (now - drop).total_seconds() <= GARAGE_CAR_WAIVER_TAIL_S:
                self._car_person_mark(ep, eid)  # whole episode through the tail
            return
        if eid not in ep["sensors"]:
            return
        val = self._car_value(eid)
        base = ep["baseline"]
        if val is None:
            # Mid-episode dropout (a Frigate restart): re-seed on the next
            # number and clear an open seen (fail toward no binding).
            base[eid] = None
            self._car_cancel_cand(ep)
            if ep["seen_at"] is not None:
                ep["seen_at"] = ep["seen_dir"] = None
                ep["person_hit"] = ep["person_unknown"] = False
                self._car_cancel_drop(ep)
            return
        if base.get(eid) is None:
            base[eid] = val  # the first number seeds, never an edge
            return
        if eid not in ep["totals"]:
            # The moving-only count never starts an episode (B-1); a rise
            # while gone is pending still means not gone yet.
            if val > base[eid] and ep["drop_at"] is not None:
                self._car_cancel_drop(ep)
            elif ep["seen_at"] is not None and ep["drop_at"] is None:
                self._car_maybe_drop(door, ep, now)
            return
        direction = self._car_total_dir(ep)
        if ep["seen_at"] is None:
            if direction is None:
                self._car_cancel_cand(ep)  # a blip back inside the hold
                return
            if ep["cand_dir"] == direction:
                return
            self._car_cancel_cand(ep)
            if (now - ep["started"]).total_seconds() > GARAGE_DEPART_BIND_S:
                return
            ep["cand_at"], ep["cand_dir"] = now, direction

            @callback
            def _seen(_now: Any = None) -> None:
                ep["seen_timer"] = None
                self._car_confirm_seen(door, ep)

            ep["seen_timer"] = self._call_later(self._hass, GARAGE_CAR_SEEN_HOLD_S, _seen)
            return
        if direction == "rise" and ep["drop_at"] is not None:
            self._car_cancel_drop(ep)  # a re-rise: not gone
            return
        if ep["drop_at"] is None:
            self._car_maybe_drop(door, ep, now)

    def _car_confirm_seen(self, door: str, ep: dict[str, Any]) -> None:
        if self._car_ep.get(door) is not ep or ep["cand_at"] is None:
            return
        direction = self._car_total_dir(ep)
        if direction != ep["cand_dir"]:
            self._car_cancel_cand(ep)
            return
        now = self._now()
        seen_at = ep["cand_at"]
        ep["seen_at"], ep["seen_dir"] = seen_at, direction
        ep["cand_at"] = ep["cand_dir"] = None
        self._cross_mark(ep, now)
        for p in ep["persons"]:
            self._car_person_mark(ep, p)
        if ep["post_gone"]:
            if direction == "rise":
                self._car_cancel_binding(door)  # D LOW: a car came back in
            return
        if direction == "rise":
            self._car_arrival_label(door, ep, seen_at)
        self._car_maybe_drop(door, ep, now, drop=seen_at if direction == "fall" else None)

    def _car_maybe_drop(self, door: str, ep: dict[str, Any], now: datetime,
                        drop: datetime | None = None) -> None:
        if ep["seen_at"] is None or ep["drop_at"] is not None:
            return
        if not self._car_all_at_baseline(ep):
            return
        drop = drop or now
        ep["drop_at"] = drop
        delay = max(GARAGE_CAR_GONE_HOLD_S, GARAGE_CAR_WAIVER_TAIL_S) - (
            now - drop).total_seconds()

        @callback
        def _confirm(_now: Any = None) -> None:
            ep["timer"] = None
            self._car_confirm_gone(door, ep, drop)

        ep["timer"] = self._call_later(self._hass, max(0.0, delay), _confirm)

    def _car_cancel_binding(self, door: str) -> None:
        pend = self._depart_pending.get(door)
        if pend is None or "car" not in (pend.get("sources") or ()):
            return
        self._cancel_car_timer(door)
        sources = set(pend["sources"]) - {"car"}
        if not sources:
            self._depart_pending.pop(door, None)
        else:
            pend["sources"] = sources

    def _cross_mark(self, ep: dict[str, Any], now: datetime) -> None:
        for eid in ep["cross"]:
            st = self._hass.states.get(eid)
            if st is not None and st.state == "on":
                ep["cross_hits"].append(now)

    def _cross_path(self, ep: dict[str, Any]) -> str:
        """The path in force at gone (Rule 4): ``settle`` (no twin),
        ``single_twin_down`` (owner: twin LOST, or its legs unreadable),
        ``single_twin_off`` (twin's vehicle detection switched off),
        ``cross_agree`` / ``cross_disagree``."""
        twins = ep.get("twins") or set()
        if not twins or not ep["cross"]:
            return "settle"
        th = self._twin_health()
        now = self._now()
        if th is not None and all(th.device_lost(d, now) for d in twins):
            return "single_twin_down"
        live = [e for e in ep["cross"]
                if (st := self._hass.states.get(e)) is not None and st.state not in _UNKNOWN]
        if not live:
            return "single_twin_down"
        if self._twin_vehicle_off(twins):
            return "single_twin_off"
        lo = ep["seen_at"] - timedelta(seconds=GARAGE_CAR_CROSS_SLACK_S)
        hi = ep["gone_at"] + timedelta(seconds=GARAGE_CAR_CROSS_SLACK_S)
        if any(lo <= t <= hi for t in ep["cross_hits"]):
            return "cross_agree"
        return "cross_disagree"

    def _xcheck_streak(self, door: str, path: str) -> None:
        """Rule 6: consecutive Frigate-only episodes with the twin live."""
        rec = self._schedule_state.setdefault("car_xcheck", {})
        cur = dict(rec.get(door) or {"streak": 0, "paged": False})
        if path == "cross_agree":
            cur = {"streak": 0, "paged": False}
        elif path == "cross_disagree":
            cur["streak"] = int(cur.get("streak", 0)) + 1
            self._xcheck_disagree_total[door] = self._xcheck_disagree_total.get(door, 0) + 1
            if cur["streak"] >= GARAGE_CAR_XCHECK_DISAGREE_PAGE_N and not cur.get("paged"):
                cur["paged"] = True
                nm = (self._hass.data.get(DOMAIN) or {}).get("notification_manager")
                if nm is not None:
                    from .base import Severity  # noqa: PLC0415

                    self._spawn(self._notify(
                        nm, Severity.MEDIUM, "Garage car check keeps disagreeing",
                        f"{self._friendly(door)}: Frigate saw a car leave "
                        f"{cur['streak']} times in a row and the Protect view of the "
                        "same camera saw no vehicle, so the car close stayed off. "
                        "Check Protect vehicle detection on that camera.",
                        "garage_car_xcheck_disagree", f"garage_auto:car_xcheck:{door}",
                    ))
        else:
            return
        rec[door] = cur
        self._save_schedule()

    def _car_all_at_baseline(self, ep: dict[str, Any]) -> bool:
        for e in ep["sensors"]:
            base = ep["baseline"].get(e)
            val = self._car_value(e)
            if base is None or val is None or val > base:
                return False
        return True

    def _car_arrival_label(self, door: str, ep: dict[str, Any], seen_at: datetime) -> None:
        """A seen after a URA auto-open of this door = the car came in:
        label only (idempotent with _watch_entry). Never an open."""
        if not ep["ura_open"] or self.auto_open is None:
            return
        last = self._last_cmd.get(door)
        if last is None or last[0] != "open_cover":
            return
        if (seen_at - last[1]).total_seconds() > GARAGE_OPEN_REVERSAL_WINDOW_S:
            return
        try:
            self.auto_open.note_car_entry(door, seen_at)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Garage auto: car entry label failed", exc_info=True)

    def _car_confirm_gone(self, door: str, ep: dict[str, Any], drop: datetime) -> None:
        if self._car_ep.get(door) is not ep or ep["drop_at"] != drop:
            return
        if ep["seen_at"] is None or not self._car_all_at_baseline(ep):
            return
        now = self._now()
        ep["gone_at"] = drop
        ep["path"] = self._cross_path(ep)
        self._xcheck_streak(door, ep["path"])
        self._car_last[door] = {
            "path": ep["path"], "seen_at": ep["seen_at"].isoformat(),
            "gone_at": drop.isoformat(), "cross_legs": list(ep["cross"]),
        }
        for p in ep["persons"]:  # the tail's last reading
            self._car_person_mark(ep, p)
        ep["car_waive"] = bool(ep["persons"]) and not (
            ep["person_hit"] or ep["person_unknown"]
        ) and (ep["path"] == "cross_agree" or self._occupancy_input_clear(door))
        if ep["seen_dir"] == "fall":
            self._car_departure(door, ep, now)
        if not ep["post_gone"]:
            self._car_log_open(door, now, True)
        # D LOW: keep watching until the door closes; a later car coming in
        # cancels the car binding, a later one leaving re-binds.
        ep.update({
            "post_gone": True, "seen_at": None, "seen_dir": None, "drop_at": None,
            "person_hit": False, "person_unknown": False,
            "baseline": {e: self._car_value(e) for e in ep["sensors"]},
        })

    def _occupancy_input_clear(self, door: str) -> bool:
        """B-1/D-M1: with no live twin, the waiver also needs at least one
        healthy garage occupancy input reading clear (``off``) at gone."""
        for eid in self.door_inputs(door).inputs:
            st = self._hass.states.get(eid)
            if st is not None and st.state == "off":
                return True
        return False

    def _car_departure(self, door: str, ep: dict[str, Any], now: datetime) -> None:
        """D2 trigger: gone with the door open and no arrival evidence."""
        if not GARAGE_CAR_DEPART_ENABLED:
            return
        if ep.get("path") == "cross_disagree":
            return  # two-NVR house: the other family saw no vehicle
        close_s = self._num(CONF_GARAGE_DEPART_CLOSE_S, GARAGE_DEPART_CLOSE_S)
        if close_s <= 0:
            return  # D2 off
        dst = self._hass.states.get(door)
        if dst is None or dst.state != "open":
            return
        if ep["ura_open"] or self.auto_open is None:
            return  # a URA open = an arrival; no auto-open = arrival unknowable
        if self.auto_open.resident_home_edge_between(
            ep["started"] - timedelta(seconds=GARAGE_CAR_ARRIVAL_EDGE_S), now
        ):
            return  # a car that drove in and stopped (turned invisible)
        due = ep["gone_at"] + timedelta(seconds=close_s)
        deadline = due + timedelta(seconds=GARAGE_DEPART_RETRY_S)
        until = self._holdoff_until.get(door)
        if (
            ep["car_waive"] and until is not None
            and self._holdoff_kind.get(door) == "manual"
        ):
            # Build correction 1: a waived binding outlives the hold-off.
            # Without the waiver the hold-off stands and the binding expires
            # inside it (no car close; D1 keeps its own path).
            deadline = max(deadline, until + timedelta(seconds=GARAGE_CAR_HOLDOFF_GRACE_S))
        self._merge_pending(door, {
            "person": None, "persons": set(), "sources": {"car"},
            "due": due, "deadline": deadline, "car_waive": bool(ep["car_waive"]),
        })

    def _merge_pending(self, door: str, new: dict[str, Any]) -> None:
        """MEDIUM-1: one D2 entry per door. A phone binding over a phone-only
        entry replaces it (unchanged); any entry touching a car merges:
        due = min, deadline = max, sources / persons = union, car_waive OR.
        A car binding arms its own ``car:<door>`` timer only when it brings
        the due forward."""
        old = self._depart_pending.get(door)
        is_car = "car" in new["sources"]
        if old is None or (not is_car and "car" not in (old.get("sources") or {"phone"})):
            self._depart_pending[door] = new
            if is_car:
                self._arm_car_timer(door, new["due"])
            return
        merged = {
            "person": old.get("person") or new.get("person"),
            "persons": set(old.get("persons") or ()) | set(new.get("persons") or ()),
            "sources": set(old.get("sources") or {"phone"}) | set(new["sources"]),
            "due": min(old["due"], new["due"]),
            "deadline": max(old["deadline"], new["deadline"]),
            "car_waive": bool(old.get("car_waive")) or bool(new.get("car_waive")),
        }
        self._depart_pending[door] = merged
        if is_car and new["due"] < old["due"]:
            self._arm_car_timer(door, new["due"])

    def _arm_car_timer(self, door: str, due: datetime) -> None:
        self._cancel_car_timer(door)
        delay = max(0.0, (due - self._now()).total_seconds())

        @callback
        def _due(_now: Any = None) -> None:
            self._depart_due_unsubs.pop(f"car:{door}", None)
            self._spawn(self.async_run_departures())

        self._depart_due_unsubs[f"car:{door}"] = self._call_later(self._hass, delay, _due)

    def _cancel_car_timer(self, door: str) -> None:
        unsub = self._depart_due_unsubs.pop(f"car:{door}", None)
        if unsub is not None:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                pass

    def _car_tick(self, now: datetime) -> None:
        """Ends unseen episodes past the bind window; the zero-fire wire."""
        for door, ep in list(self._car_ep.items()):
            if ep["seen_at"] is None and (
                (now - ep["started"]).total_seconds() > GARAGE_DEPART_BIND_S
            ):
                self._car_end(door, now, "unseen")
        cutoff = now - timedelta(days=GARAGE_CAR_SILENT_WINDOW_D)
        for door in self._doors:
            rows = [seen for d, at, seen in self._car_ep_log if d == door and at >= cutoff]
            if len(rows) < GARAGE_CAR_SILENT_MIN_OPENS or any(rows):
                continue
            key = f"car_silent:{door}"
            today = dt_util.as_local(now).date().isoformat()
            if self._nm_sent.get(key) == today:
                continue
            self._nm_sent[key] = today
            nm = (self._hass.data.get(DOMAIN) or {}).get("notification_manager")
            if nm is None:
                continue
            from .base import Severity  # noqa: PLC0415

            self._spawn(self._notify(
                nm, Severity.LOW, "Garage car signal is silent",
                f"{self._friendly(door)} opened {len(rows)} times in "
                f"{GARAGE_CAR_SILENT_WINDOW_D} days and its garage camera never saw "
                "a car move. Check Frigate car tracking on that camera.",
                "garage_car_signal_silent", f"garage_auto:car_silent:{door}",
            ))

    def _car_snapshot(self) -> dict[str, Any]:
        def _iso(t: Any) -> Any:
            return t.isoformat() if isinstance(t, datetime) else t

        return {
            "garage_auto_car_sources": {
                d: {"cameras": list(r.car.cameras), "source": r.car.source,
                    "health": list(r.car.health)}
                for d, r in self._inputs_cache.items()
            },
            "garage_auto_car_episode": {
                d: {"started": _iso(ep["started"]), "baseline": dict(ep["baseline"]),
                    "seen_at": _iso(ep["seen_at"]), "drop_at": _iso(ep["drop_at"]),
                    "person_on_camera": ep["person_hit"],
                    "person_count_unknown": ep["person_unknown"],
                    "cross_legs": list(ep["cross"])}
                for d, ep in self._car_ep.items()
            },
            "garage_auto_car_last_gone": {d: dict(v) for d, v in self._car_last.items()},
            "garage_auto_car_xcheck": {
                "disagree_total": dict(self._xcheck_disagree_total),
                "streak": {d: dict(v) for d, v in
                           (self._schedule_state.get("car_xcheck") or {}).items()},
            },
            "garage_auto_departure_sources": {
                d: sorted(p.get("sources") or {"phone"})
                for d, p in self._depart_pending.items()
            },
        }

    # ------------------------------------------------------------------ D1

    @callback
    def _on_tick_cb(self, _now: Any = None) -> None:
        self._spawn(self.async_tick())

    async def async_tick(self) -> None:
        """D1 empty-garage close + the D2 retry, one pass."""
        if not self._sc_live():
            return
        now = self._now()
        # Warm the per-door inputs cache (display/derivation only, cached for
        # GARAGE_INPUT_RESOLVE_TTL_S) so snapshot() and the options page show
        # the derived cameras before any door event. Runs whatever the
        # auto-close switch or observation mode say.
        # Review MED-1: only once HA is running (all room entries set up), so
        # a boot-time resolution never caches an empty room_coords list.
        for door in (self._doors if getattr(self._hass, "is_running", False) else ()):
            try:
                self.door_inputs(door)
            except Exception:  # noqa: BLE001 — display warm-up never breaks the tick
                _LOGGER.debug("Garage auto: inputs warm-up failed for %s", door,
                              exc_info=True)
        for door in self._doors:
            st = self._hass.states.get(door)
            if st is not None and st.state in _TRAVEL:
                if self.door_health(door, now=now) == "door_stuck":
                    self._mark_unhealthy(door, "door_stuck")
        if not getattr(self._sc, "observation_mode", False):
            for door in self._doors:
                self._maybe_ask_close(door, now)
        self._tripwire_d1(now)
        self._car_tick(now)
        if self.auto_open is not None:
            self.auto_open.tick(now)
        # B3 (T4): the shut-by schedule is independent of the auto-close
        # switch, so its re-arm, silent trip-wire and retries run BEFORE the
        # auto_close_enabled return.
        self._arm_schedule()
        await self._schedule_dst_gap_run(now)
        self._schedule_silent_check(now)
        await self._run_schedule_retries(now)
        if not self.auto_close_enabled():
            return
        await self.async_run_departures()
        for door in self._doors:
            await self._maybe_empty_close(door, now)

    # ------------------------------------------------------------------ B3

    def shut_by_time(self) -> dt_time | None:
        """The knob (rung 3), read live: None = no schedule."""
        return parse_shut_by(self._cfg().get(CONF_GARAGE_SHUT_BY_TIME, DEFAULT_GARAGE_SHUT_BY_TIME))

    def _local_date(self, now: datetime) -> str:
        return self._as_local(now).date().isoformat()

    def _get_schedule_store(self) -> Any:
        if self._schedule_store is None:
            from homeassistant.helpers.storage import Store  # noqa: PLC0415

            self._schedule_store = Store(self._hass, 1, SCHEDULE_STORE_KEY)
        return self._schedule_store

    def _schedule_payload(self) -> dict[str, Any]:
        """Dates + the armed time + the pending retries (review D-M3: a
        close blocked at 23:00 must still retry / alert after a 23:05
        restart inside the 60-min window)."""
        out = dict(self._schedule_state)
        out["pending"] = {
            d: {"deadline": p["deadline"].isoformat(), "since": p["since"].isoformat()}
            for d, p in self._schedule_pending.items()
        }
        return out

    def _save_schedule(self) -> None:
        if not self._schedule_store_ok:
            return
        try:
            self._get_schedule_store().async_delay_save(self._schedule_payload, 1)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Garage auto: schedule save failed", exc_info=True)

    @staticmethod
    def _parse_iso(value: Any) -> datetime | None:
        if not isinstance(value, str):
            return None
        try:
            out = datetime.fromisoformat(value)
        except ValueError:
            return None
        return out if out.tzinfo is not None else None

    async def _async_setup_schedule(self, now: datetime) -> None:
        """Load the persisted record, arm the timer, run the restart catch-up.

        Review D-M2: the catch-up runs only for a shut-by time that was
        already ARMED before the restart / reload (persisted ``armed_time``
        equals the knob now). A knob that changed while URA was down, or a
        reload that changed it together with a non-suppressed key, never
        fires retroactively: if the new time is already past today the run
        is stamped ``set_after_time`` so the silent trip-wire stays quiet."""
        try:
            raw = await self._get_schedule_store().async_load() or {}
            if not isinstance(raw, dict):
                raise ValueError("bad schedule store payload")
            alerted = raw.get("alerted_local_date") or {}
            self._schedule_state = {
                "last_run_local_date": raw.get("last_run_local_date"),
                "last_run_outcome": raw.get("last_run_outcome"),
                "alerted_local_date": dict(alerted) if isinstance(alerted, dict) else {},
                "silent_paged_local_date": raw.get("silent_paged_local_date"),
                "armed_time": raw.get("armed_time"),
                "car_xcheck": dict(raw.get("car_xcheck") or {})
                if isinstance(raw.get("car_xcheck"), dict) else {},
                "car_open_log": list(raw.get("car_open_log") or [])
                if isinstance(raw.get("car_open_log"), list) else [],
            }
            for row in self._schedule_state["car_open_log"]:
                try:
                    d, t, seen = row
                    at = self._parse_iso(t)
                except (TypeError, ValueError):
                    continue
                if at is not None:
                    self._car_ep_log.append((d, at, bool(seen)))
            pending = raw.get("pending") or {}
            if isinstance(pending, dict):
                for door, rec in pending.items():
                    if door not in self._doors or not isinstance(rec, dict):
                        continue
                    deadline = self._parse_iso(rec.get("deadline"))
                    since = self._parse_iso(rec.get("since"))
                    if deadline is None or since is None or now >= deadline:
                        continue  # window over (or corrupt): nothing to resume
                    self._schedule_pending[door] = {"deadline": deadline, "since": since}
            self._schedule_store_ok = True
        except Exception:  # noqa: BLE001
            # Fail SAFE for the dates: with no store a restart could re-run
            # or re-alert, so the schedule stays off until the store works.
            _LOGGER.warning("Garage auto: schedule store load failed; shut-by off",
                            exc_info=True)
            self._schedule_store_ok = False
            return
        prev_armed = self._schedule_state.get("armed_time")
        self._arm_schedule(setup=True)
        want = self.shut_by_time()
        if want is None:
            return
        if prev_armed == want.isoformat():
            await self._schedule_catch_up(now)
        else:
            # Changed while down / by a reload: never a retroactive run.
            self._stamp_if_past(now, "set_after_time")

    def _stamp_if_past(self, now: datetime, outcome: str) -> None:
        """Record today's run as ``outcome`` (no close) when the knob instant
        has already passed today and no run is stamped (reviews A1 / B-M2 /
        D-L1: the trip-wire must not page for a run that could not happen)."""
        knob, _exists = self._knob_today(now)
        if knob is None:
            return
        today = self._local_date(now)
        if self._schedule_state.get("last_run_local_date") == today:
            return
        if not self._knob_passed(now):
            return
        self._schedule_state["last_run_local_date"] = today
        self._schedule_state["last_run_outcome"] = outcome
        self._save_schedule()

    def _arm_schedule(self, *, setup: bool = False) -> None:
        """(Re-)register the daily local-time timer when the knob changed.
        Never fires on the change itself; blank = no timer. A change to a
        time already past today stamps today's run ``set_after_time``
        (not at setup: the restart path decides that itself)."""
        if self._torn_down or not self._schedule_store_ok:
            return
        want = self.shut_by_time()
        if want == self._schedule_armed and (want is None or self._schedule_unsub is not None):
            return
        if self._schedule_unsub is not None:
            try:
                self._schedule_unsub()
            except Exception:  # noqa: BLE001
                pass
            self._schedule_unsub = None
        changed = want != self._schedule_armed
        self._schedule_armed = want
        self._schedule_state["armed_time"] = want.isoformat() if want is not None else None
        if changed and not setup and want is not None:
            self._stamp_if_past(self._now(), "set_after_time")
        self._save_schedule()
        if changed:
            # Review B-M1: the time entity (reload-suppressed key) re-reads
            # the option on the Security entities signal.
            try:
                async_dispatcher_send(self._hass, SIGNAL_SECURITY_ENTITIES_UPDATE)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Garage auto: shut-by refresh dispatch failed", exc_info=True)
        if want is None:
            return
        # All three fields set: second=None would fire every second of the
        # minute (plan §11 #6). Local time (HA's configured zone).
        self._schedule_unsub = self._track_time_change(
            self._hass, self._on_schedule_cb,
            hour=want.hour, minute=want.minute, second=want.second,
        )

    @callback
    def _on_schedule_cb(self, now: Any = None) -> None:
        self._spawn(self.async_run_schedule(self._now(), outcome="fired"))

    def _knob_today(self, now: datetime) -> tuple[datetime | None, bool]:
        """(today's shut-by instant on the local day of ``now``, exists).

        Review A4: on the spring-forward day a wall time inside the skipped
        hour does not exist; ``exists`` is False and the instant returned is
        the one the pre-gap offset resolves to (after the gap), used only
        for the catch-up / trip-wire windows."""
        t = self.shut_by_time()
        if t is None:
            return None, True
        local = self._as_local(now)
        cand = local.replace(hour=t.hour, minute=t.minute, second=t.second,
                             microsecond=0, fold=0)
        if cand.tzinfo is None:
            return cand, True
        rt = cand.astimezone(dt_util.UTC).astimezone(cand.tzinfo)
        if rt.replace(tzinfo=None) == cand.replace(tzinfo=None):
            return cand, True
        return rt, False

    def _knob_passed(self, now: datetime) -> bool:
        """Has the shut-by WALL time passed today? Wall-clock compare, so a
        time inside a DST gap counts as passed from the first valid minute
        after it (review A4)."""
        t = self.shut_by_time()
        if t is None:
            return False
        local = self._as_local(now)
        return (local.hour, local.minute, local.second) >= (t.hour, t.minute, t.second)

    async def _schedule_catch_up(self, now: datetime) -> None:
        """Restart inside the retry window with no run today -> run once
        (``catch_up_all_closed`` when nothing is open); after the window
        the run is stamped ``catch_up_window_missed`` (no close, no page).
        A run that already happened today is never repeated (no curfew, T3)."""
        knob, _exists = self._knob_today(now)
        if knob is None:
            return
        local = self._as_local(now)
        if local < knob:
            return  # later today: the timer fires it
        if local >= knob + timedelta(minutes=GARAGE_SHUT_BY_RETRY_WINDOW_MIN):
            self._stamp_if_past(now, "catch_up_window_missed")
            return
        started = knob.astimezone(now.tzinfo) if now.tzinfo else knob
        if not any(
            getattr(self._hass.states.get(d), "state", None) == "open" for d in self._doors
        ):
            await self.async_run_schedule(now, started=started, outcome="catch_up_all_closed")
            return
        await self.async_run_schedule(now, started=started, outcome="catch_up")

    async def _schedule_dst_gap_run(self, now: datetime) -> None:
        """Review A4: HA's time tracker skips a pattern inside the skipped
        hour for the whole day, so on that day the tick runs the schedule
        at the first valid minute after the wall time."""
        if not self._schedule_store_ok:
            return
        knob, exists = self._knob_today(now)
        if knob is None or exists:
            return
        if not self._knob_passed(now):
            return
        if self._schedule_state.get("last_run_local_date") == self._local_date(now):
            return
        await self.async_run_schedule(now, outcome="dst_gap_tick")

    async def async_run_schedule(self, now: datetime, *, started: datetime | None = None,
                                 outcome: str = "fired") -> None:
        """The daily run: once per local day (persisted, with the outcome),
        every open door gets ``request_close(D, "schedule")`` behind
        INV-G3/G4/G6."""
        if not self._sc_live() or not self._schedule_store_ok:
            return
        today = self._local_date(now)
        if self._schedule_state.get("last_run_local_date") == today:
            return
        self._schedule_state["last_run_local_date"] = today
        self._schedule_state["last_run_outcome"] = outcome
        self._save_schedule()
        started = started or now
        deadline = started + timedelta(minutes=GARAGE_SHUT_BY_RETRY_WINDOW_MIN)
        for door in self._doors:
            st = self._hass.states.get(door)
            if st is None or st.state != "open":
                continue  # already closed / not open = done for today
            self._schedule_pending[door] = {"deadline": deadline, "since": started}
            self._save_schedule()
            await self._schedule_try(door, now)

    async def _schedule_try(self, door: str, now: datetime) -> None:
        """One attempt + the outcome table (plan §7 B3)."""
        pend = self._schedule_pending.get(door)
        if pend is None:
            return
        run_date = self._local_date(pend["since"])
        if (
            SECURITY_LOCK_RETRY_CAP > 0
            and self._close_failures.get(door, 0) >= SECURITY_LOCK_RETRY_CAP
        ):
            # Retry cap reached (shared with every closer): hard refusal.
            self._drop_pending(door)
            self._schedule_alert(door, run_date, "it did not close after repeated tries")
            return
        outcome = await self.request_close(door, "schedule")
        if outcome in (SENT, OBSERVATION) or outcome.startswith("already_"):
            # Sent (read-back pages close_failed = today's alert if it fails),
            # observation (one decision-log row) or already closed: done.
            self._drop_pending(door)
            return
        if outcome == "blocked":
            # INV-G3 holds (occupied / recent / vehicle edge / hold-off /
            # input): keep retrying on the tick; alert once after the grace.
            if (now - pend["since"]).total_seconds() >= GARAGE_SHUT_BY_ALERT_AFTER_MIN * 60:
                why = ", ".join(self.last_decision.get("blockers") or []) or "blocked"
                self._schedule_alert(door, run_date, why)
            return
        if outcome in ("in_flight", "readback_window"):
            return  # another command is moving it; try again next tick
        # Hard refusal: unverified platform, stuck / unknown door, SC not
        # running, call failed.
        self._drop_pending(door)
        self._schedule_alert(door, run_date, outcome)

    def _drop_pending(self, door: str) -> None:
        if self._schedule_pending.pop(door, None) is not None:
            self._save_schedule()

    async def _run_schedule_retries(self, now: datetime) -> None:
        if not self._schedule_pending or not self._sc_live():
            return
        for door, pend in list(self._schedule_pending.items()):
            if now >= pend["deadline"]:
                self._drop_pending(door)  # window over: stop for today
                continue
            st = self._hass.states.get(door)
            if st is not None and st.state in ("closed", "closing"):
                self._drop_pending(door)
                continue
            await self._schedule_try(door, now)

    def _schedule_alerted_today(self, door: str, now: datetime) -> bool:
        """Review D-L2: did the shut-by alert for ``door`` already go out for
        a run dated today? (The helper's close_failed page then stays quiet:
        one notice per door per night.)"""
        alerted = self._schedule_state.get("alerted_local_date") or {}
        return alerted.get(door) == self._local_date(now)

    def _schedule_alert(self, door: str, run_date: str, why: str) -> None:
        """One alert per door per RUN (keyed on the run's local date, review
        A3: an alert after midnight must not eat the next day's), persisted;
        carries the Close action (tap = request_close(D, "operator_button",
        alert=True))."""
        alerted = self._schedule_state.setdefault("alerted_local_date", {})
        if alerted.get(door) == run_date:
            return
        alerted[door] = run_date
        self._save_schedule()
        nm = (self._hass.data.get(DOMAIN) or {}).get("notification_manager")
        if nm is None:
            return
        from .base import Severity  # noqa: PLC0415

        t = self.shut_by_time()
        when = f"{t.hour:02d}:{t.minute:02d}" if t is not None else "the daily"
        self._spawn(self._notify(
            nm, Severity.MEDIUM,
            f"{self._friendly(door)} still open after the {when} close",
            f"{self._friendly(door)} is still open after the {when} close ({why}). "
            "Tap Close to close it.",
            "garage_shut_by_open", f"garage_auto:schedule:{door}",
            actions=[{"action": f"{GARAGE_CLOSE_ACTION_PREFIX}{door}", "title": "Close"}],
        ))

    def _schedule_silent_check(self, now: datetime) -> None:
        """Trip-wire 1: time set, knob + one tick passed today, no run today
        -> one page per local day (persisted)."""
        if not self._schedule_store_ok:
            return
        knob, _exists = self._knob_today(now)
        if knob is None:
            return
        local = self._as_local(now)
        if local < knob + timedelta(seconds=GARAGE_AUTO_TICK_S):
            return
        today = self._local_date(now)
        if self._schedule_state.get("last_run_local_date") == today:
            return
        if self._schedule_state.get("silent_paged_local_date") == today:
            return
        self._schedule_state["silent_paged_local_date"] = today
        self._save_schedule()
        self._page_once(
            "schedule_silent", "Garage shut-by did not run",
            f"The {knob.strftime('%H:%M')} garage close did not run today. "
            "Check the shut-by time entity and the Security coordinator.",
            hazard="garage_auto_tripwire", location="garage_auto:schedule_silent",
        )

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

    def _tripwire_d1(self, now: datetime) -> None:
        """Zero-fire trip-wire: the sweep closed >= N doors in the window
        while D1/D2 closed none (D1 is blind on that garage)."""
        cutoff = now - timedelta(days=GARAGE_TRIPWIRE_WINDOW_D)
        recent = [(r, at) for r, at in self._sent_closes if at >= cutoff]
        sweeps = sum(1 for r, _ in recent if r == "sweep")
        own = sum(1 for r, _ in recent if r in ("empty_garage", "departure"))
        if sweeps >= GARAGE_TRIPWIRE_SWEEP_CLOSES and own == 0:
            self._page_once(
                "tripwire_d1", "Garage auto-close never fires",
                f"The hourly lock check closed a garage {sweeps} times in "
                f"{GARAGE_TRIPWIRE_WINDOW_D} days but the empty-garage / "
                "departure close closed none. Check the garage occupancy inputs.",
                hazard="garage_auto_tripwire", location="garage_auto:tripwire_d1",
            )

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
            "garage_auto_vehicle_sources": {
                d: list(self._inputs_cache[d].garage_vehicle) for d in self._inputs_cache
            },
            "arrival_exterior_vehicle_sources": {
                d: list(self._inputs_cache[d].exterior_vehicle) for d in self._inputs_cache
            },
            "garage_auto_rejected_approach_cameras": {
                d: dict(self._inputs_cache[d].rejected_cameras)
                for d in self._inputs_cache if self._inputs_cache[d].rejected_cameras
            },
            "garage_auto_approach_cameras_in_garage_area": {
                d: list(c) for d, c in self._approach_in_garage_area.items()
            },
            "garage_shut_by_time": (
                self._schedule_armed.isoformat() if self._schedule_armed else None
            ),
            "garage_shut_by_last_run": self._schedule_state.get("last_run_local_date"),
            "garage_shut_by_last_outcome": self._schedule_state.get("last_run_outcome"),
            "garage_shut_by_pending": sorted(self._schedule_pending),
            **self._car_snapshot(),
            **(self.auto_open.snapshot() if self.auto_open is not None else {}),
        }


# ===========================================================================
# GARAGE-ARRIVE-DEPART-AUTO-1 D4: the auto-open consumer (plan rev 2 §5 D4 +
# operator amendment). Policy for the `garage_open` decision lives here
# (manual §5.5: policy in the consumer). Every open goes through
# GarageAutoController._issue_garage_command(door, "open_cover", ...) with
# ``open_check`` = this controller's INV-G2 gates, re-checked inside the
# helper after its last await (INV-G1, INV-G2).
# ===========================================================================

AUTO_OPEN_STORE_KEY = f"{DOMAIN}.garage_auto_open"
_DECISION_ID = "garage_open"
_PENDING = "pending"
# A-H2: states of an entry-evidence entity that mean "someone/something came in".
_ENTRY_STATES = frozenset({"on", "home", "detected"})
_DONE = "done"


class AutoOpenController:
    """D4: auto-open, ask prompt, "I'm arriving" fail-safe, no-entry close."""

    def __init__(self, ctrl: GarageAutoController, *, store: Any = None) -> None:
        self._c = ctrl
        self._hass = ctrl._hass
        self._store = store
        self._store_ok = False
        self._opened: dict[str, dict[str, Any]] = {}
        self._last_open_at: dict[str, str] = {}  # per door (existing hold-off)
        # B2b / INV-C2: per PERSON, persisted: no second open for P on ANY
        # door within AUTO_OPEN_EPISODE_MAX_S of P's last open (the uuid ring
        # key does not survive a restart; this does).
        self._last_open_person: dict[str, str] = {}
        # B2f: (person, door, lead_s, at iso) of acted opens, persisted
        # (bounded) for the lead-share trip-wire window.
        self._leads: deque = deque(maxlen=200)
        # door -> {"person", "door_open_at", "arrival_at", "unsub"} while a
        # URA-opened door waits for its lead measurement.
        self._lead_watch: dict[str, dict[str, Any]] = {}
        self._prompted: set[str] = set()
        self._timers: dict[str, list[Any]] = {}
        self._confirm_unsubs: dict[str, Any] = {}
        self._entry_unsubs: dict[str, Any] = {}  # A-H2 entry-evidence watch
        self._prompt_hint: dict[tuple[str, str], Any] = {}  # A-L3 / D-L3
        self._failsafe_noted: dict[str, datetime] = {}  # A-L2
        self._ask_clamp_logged = False  # A-L1
        self._setup_at: datetime | None = None
        self._listener = None
        self._registered = False
        self._manual_opens: deque = deque(maxlen=200)
        self._home_edges: dict[str, datetime] = {}
        self._arrivals: deque = deque(maxlen=200)
        self._last_in_car: dict[str, datetime] = {}
        # GARAGE-ONE-STEP-TURN-ON-1 (additive Store fields, no version bump):
        # sticky phones, door votes, car-BT counters, persisted setup pages.
        self._phones_seen: dict[str, dict[str, str]] = {}
        self._door_votes: dict[str, list[list[str]]] = {}
        self._car_bt: dict[str, dict[str, dict[str, Any]]] = {}
        self._setup_paged: dict[str, dict[str, str]] = {}
        # In memory: resident home edges (person, at, stale) for pairing,
        # manual opens awaiting their vote (decided only once the pairing
        # window has closed, so a cast vote is final and a restart can only
        # lose a pending one, never freeze a wrong one; review D-MED-3), the
        # per-person paired arrivals (trip-wires), the first setup tick.
        self._pair_edges: deque = deque(maxlen=200)
        self._pending_opens: deque = deque(maxlen=200)
        self._person_arrivals: dict[str, deque] = {}
        self._door_vote_at: dict[str, datetime] = {}
        self._setup_first_tick: datetime | None = None
        self.last_open: dict[str, Any] = {}
        self.diag: deque = deque(maxlen=GARAGE_DIAG_RING_MAX)

    # ---------------------------------------------------------------- setup

    def _get_store(self) -> Any:
        if self._store is None:
            from homeassistant.helpers.storage import Store  # noqa: PLC0415

            self._store = Store(self._hass, 1, AUTO_OPEN_STORE_KEY)
        return self._store

    async def async_setup(self) -> None:
        self._setup_at = self._c.now()
        try:
            raw = await self._get_store().async_load() or {}
            if not isinstance(raw, dict):
                raise ValueError("bad store payload")
            self._opened = dict(raw.get("opened") or {})
            self._last_open_at = dict(raw.get("last_open_at") or {})
            self._last_open_person = dict(raw.get("last_open_person") or {})
            self._leads = deque(
                [tuple(x) for x in (raw.get("leads") or []) if isinstance(x, (list, tuple))],
                maxlen=200,
            )
            self._load_learned(raw)
            self._store_ok = True
        except Exception:  # noqa: BLE001
            # Load failure fails CLOSED: no URA open (plan D4 test).
            _LOGGER.warning("Garage auto-open: store load failed; opens blocked",
                            exc_info=True)
            self._store_ok = False
        self.register_decision()
        listeners = self._hass.data.setdefault(DOMAIN, {}).setdefault(
            "arrival_confidence_listeners", []
        )
        self._listener = self._on_confidence
        listeners.append(self._listener)

    async def async_teardown(self) -> None:
        listeners = (self._hass.data.get(DOMAIN) or {}).get("arrival_confidence_listeners")
        if listeners is not None and self._listener in listeners:
            listeners.remove(self._listener)
        for unsubs in self._timers.values():
            for u in unsubs:
                try:
                    u()
                except Exception:  # noqa: BLE001
                    pass
        self._timers.clear()
        for u in [*self._confirm_unsubs.values(), *self._entry_unsubs.values(),
                  *(w.get("unsub") for w in self._lead_watch.values())]:
            if u is None:
                continue
            try:
                u()
            except Exception:  # noqa: BLE001
                pass
        self._confirm_unsubs.clear()
        self._entry_unsubs.clear()
        self._lead_watch.clear()

    # ---------------------------------------------------------------- config

    def _cfg(self) -> dict[str, Any]:
        return self._c._cfg()

    def enabled(self) -> bool:
        from ..const import (  # noqa: PLC0415
            CONF_SECURITY_AUTO_OPEN_ENABLED,
            DEFAULT_SECURITY_AUTO_OPEN_ENABLED,
        )

        return bool(self._cfg().get(
            CONF_SECURITY_AUTO_OPEN_ENABLED, DEFAULT_SECURITY_AUTO_OPEN_ENABLED
        ))

    def persons(self) -> list[str]:
        from ..const import CONF_SECURITY_AUTO_OPEN_PERSONS  # noqa: PLC0415

        raw = self._cfg().get(CONF_SECURITY_AUTO_OPEN_PERSONS) or []
        if isinstance(raw, str):
            raw = [raw]
        return [p for p in raw if isinstance(p, str) and p]

    def _scored_persons(self) -> list[str]:
        """Who the producer scores (every resident, B2e) for the trip-wires;
        the allowlist (:meth:`persons`) stays the ACTING gate."""
        prod = self._producer()
        if prod is not None:
            try:
                return list(prod.persons())
            except Exception:  # noqa: BLE001
                pass
        return self.persons()

    def effective_doors(self, person: str) -> list[str]:
        """B2b (T6) + GARAGE-ONE-STEP-TURN-ON-1 D1.5: the person's profile
        ``garage_doors`` that are configured covers (explicit wins); else the
        door learned from resident-only paired arrivals; else every
        configured door (``garage_derive.derive_doors``)."""
        from ..garage_derive import derive_doors  # noqa: PLC0415
        from ..person_profiles import garage_doors, get_person_profile  # noqa: PLC0415

        doors = list(self._c._doors)
        try:
            bound = garage_doors(get_person_profile(self._cfg(), person))
        except Exception:  # noqa: BLE001
            bound = []
        return derive_doors(bound, doors, self._door_votes.get(person) or [])[0]

    def ring_key(self, person: str, rec: dict[str, Any] | None) -> str:
        """INV-C2: the once-per-ARRIVAL key spans every door."""
        return f"{person}|{(rec or {}).get('episode_hint')}"

    def required_signals(self) -> tuple[str, ...]:
        from ..const import (  # noqa: PLC0415
            CONF_GARAGE_OPEN_REQUIRED_SIGNALS,
            GARAGE_OPEN_REQUIRED_SIGNALS,
        )

        raw = self._cfg().get(CONF_GARAGE_OPEN_REQUIRED_SIGNALS, GARAGE_OPEN_REQUIRED_SIGNALS)
        if isinstance(raw, str):
            raw = [raw]
        return tuple(str(x) for x in (raw or ()))

    def target_per_month(self) -> float:
        from ..const import (  # noqa: PLC0415
            CONF_GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH,
            GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH,
        )

        try:
            return float(self._cfg().get(
                CONF_GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH,
                GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH,
            ))
        except (TypeError, ValueError):
            return float(GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH)

    def confirm_entities(self) -> list[str]:
        from ..const import CONF_GARAGE_CONFIRM_ENTITIES  # noqa: PLC0415

        raw = self._cfg().get(CONF_GARAGE_CONFIRM_ENTITIES) or []
        if isinstance(raw, str):
            raw = [raw]
        return [e for e in raw if isinstance(e, str) and e]

    def open_override(self) -> float | None:
        from ..const import CONF_GARAGE_OPEN_MIN_CONFIDENCE  # noqa: PLC0415

        try:
            v = float(self._cfg().get(CONF_GARAGE_OPEN_MIN_CONFIDENCE, 0.0) or 0.0)
        except (TypeError, ValueError):
            return None
        return v if 0.0 < v <= 1.0 else None

    def open_threshold(self, res: Any) -> float | None:
        override = self.open_override()
        # Training plan §5.7: the option wins; the calibrator is told so it
        # can show "fixed by option" beside the house's own number.
        cal = self._calibrator()
        if cal is not None and hasattr(cal, "note_override"):
            try:
                cal.note_override(_DECISION_ID, override)
            except Exception:  # noqa: BLE001
                pass
        if override is not None:
            return override
        t = getattr(res, "threshold", None)
        return float(t) if t is not None else None

    def threshold_source(self, res: Any) -> str | None:
        """Which value is in effect: the operator's
        ``garage_open_min_confidence`` override wins over the calibrator."""
        if self.open_override() is not None:
            return "operator_min_confidence"
        if getattr(res, "threshold", None) is not None:
            return f"calibrator:{getattr(res, 'state', None)}"
        return None

    def ask_threshold(self, res: Any) -> float | None:
        """None = no prompts. Option absent = learned fraction x the open
        threshold; 0 = off."""
        from ..const import (  # noqa: PLC0415
            CONF_GARAGE_ASK_MIN_CONFIDENCE,
            GARAGE_ASK_FRACTION_OF_OPEN,
        )

        cfg = self._cfg()
        if CONF_GARAGE_ASK_MIN_CONFIDENCE in cfg:
            try:
                v = float(cfg.get(CONF_GARAGE_ASK_MIN_CONFIDENCE) or 0.0)
            except (TypeError, ValueError):
                return None
            if v <= 0.0:
                return None
            t = self.open_threshold(res)
            if t is not None and v >= t:
                # A-L1: an ask at/above the open threshold is an empty band;
                # clamp to the learned band edge below the open threshold.
                if not self._ask_clamp_logged:
                    self._ask_clamp_logged = True
                    _LOGGER.warning(
                        "Garage auto-open: ask confidence %.2f >= open threshold %.2f; "
                        "using %.2f", v, t, t * GARAGE_ASK_FRACTION_OF_OPEN,
                    )
                return t * GARAGE_ASK_FRACTION_OF_OPEN
            return v
        t = self.open_threshold(res)
        return t * GARAGE_ASK_FRACTION_OF_OPEN if t is not None else None

    def no_entry_s(self) -> float:
        from ..const import AUTO_OPEN_NO_ENTRY_S, CONF_AUTO_OPEN_NO_ENTRY_S  # noqa: PLC0415

        return self._c._num(CONF_AUTO_OPEN_NO_ENTRY_S, AUTO_OPEN_NO_ENTRY_S)

    # ----------------------------------------------------------- calibrator

    def _calibrator(self) -> Any:
        return (self._hass.data.get(DOMAIN) or {}).get("decision_calibrator")

    def _threshold_source_now(self) -> str | None:
        cal = self._calibrator()
        try:
            res = cal.result(_DECISION_ID) if cal is not None else None
        except Exception:  # noqa: BLE001
            res = None
        return self.threshold_source(res)

    def _producer(self) -> Any:
        return (self._hass.data.get(DOMAIN) or {}).get("arrival_approach")

    def register_decision(self) -> bool:
        """Seam C2: register `garage_open` (idempotent by ledger hash)."""
        cal = self._calibrator()
        if cal is None or not self._c._doors:
            return False
        from .. import arrival_approach as AA  # noqa: PLC0415
        from ..const import (  # noqa: PLC0415
            GARAGE_OPEN_CO_SUBJECT_S,
            GARAGE_OPEN_CONFIRM_WINDOW_S,
            GARAGE_OPEN_EPISODE_GAP_S,
            GARAGE_OPEN_LABEL_WINDOW_S,
            GARAGE_OPEN_REVERSAL_WINDOW_S,
        )
        from ..const import GARAGE_OPEN_DEFAULT_THRESHOLD  # noqa: PLC0415
        from .decision_calibration import (  # noqa: PLC0415
            DecisionSpec,
            DecisionTarget,
            SetupStep,
        )

        required = self.required_signals()
        confirm = tuple(self.confirm_entities())
        spec = DecisionSpec(
            decision_id=_DECISION_ID, safety_class="access",
            signals=AA.SIGNAL_SCHEMA, score_fn=AA.score,
            score_fn_version=AA.SCORE_FN_VERSION,
            gate_fn=lambda sig: AA.gate(sig, required),
            gate_fn_version=AA.gate_version(required),
            targets=tuple(
                DecisionTarget(
                    label_entity=d, confirm_entities=confirm,
                    close_extra_s=(lambda d=d: self._c.closing_delay_s(d)),  # A-M1
                )
                for d in self._c._doors
            ),
            episode_gap_s=GARAGE_OPEN_EPISODE_GAP_S,
            label_window_s=GARAGE_OPEN_LABEL_WINDOW_S,
            reversal_window_s=GARAGE_OPEN_REVERSAL_WINDOW_S,
            confirm_window_s=GARAGE_OPEN_CONFIRM_WINDOW_S,
            co_subject_s=GARAGE_OPEN_CO_SUBJECT_S,
            ura_attribution_s=GARAGE_URA_ATTRIBUTION_S,
            record_floor=0.0,
            target_false_per_month=self.target_per_month(),
            seed_prior="DECISION_PRIOR_GARAGE_OPEN_V1",
            # Setup calibration D4 (training plan §5.5-5.6): the default the
            # allowlist opt-in acts at, one guided drive-in per allowlisted
            # person, no day-0 history fit (score inputs are not in the DB).
            default_t=GARAGE_OPEN_DEFAULT_THRESHOLD,
            setup_steps=(SetupStep("drive_in", "Drive in once with your phone"),),
            subjects_fn=self.persons,
        )
        try:
            cal.register(spec, self._c.now())
            self._registered = True
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Garage auto-open: calibrator register failed", exc_info=True)
            return False
        self._apply_pending_optin(cal)
        return True

    def _apply_pending_optin(self, cal: Any) -> None:
        """Training fix-up A-M2 / B-B1: an allowlist save whose implicit
        opt-in could not apply (decision not registered yet, target 0, ...)
        recorded ``garage_auto_open_accepted_at``; apply it now, but only
        for a decision that was NEVER opted in (no point; ``off`` keeps its
        point, so a turned-off decision is never re-enabled here) and only
        while someone is allowlisted."""
        from ..const import (  # noqa: PLC0415
            CONF_GARAGE_AUTO_OPEN_ACCEPTED_AT,
            GARAGE_OPEN_DEFAULT_THRESHOLD,
        )

        if not self._cfg().get(CONF_GARAGE_AUTO_OPEN_ACCEPTED_AT) or not self.persons():
            return
        try:
            res = cal.result(_DECISION_ID)
            if getattr(res, "point_t", None) is not None or res.state != "training":
                return
            if cal.accept_default(_DECISION_ID, GARAGE_OPEN_DEFAULT_THRESHOLD, self._c.now()):
                _LOGGER.info("Garage auto-open: recorded opt-in applied at registration")
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Garage auto-open: pending opt-in failed", exc_info=True)

    # -------------------------------------------------------------- gates

    def _house_state(self) -> str:
        manager = (self._hass.data.get(DOMAIN) or {}).get("coordinator_manager")
        hs = getattr(manager, "house_state", None)
        return str(getattr(hs, "value", hs) or "").lower()

    def _lockout_engaged(self, door: str) -> bool:
        from ..const import CONF_SECURITY_LOCKOUT_ENTITIES  # noqa: PLC0415

        regime = getattr(self._c._sc, "lock_regime", None)
        reason = getattr(regime, "reason", None) if regime is not None else None
        if reason not in (None, "", "none"):
            return True
        raw = self._cfg().get(CONF_SECURITY_LOCKOUT_ENTITIES) or []
        if isinstance(raw, str):
            raw = [raw]
        try:
            reg = self._c._er_fn()
            dent = reg.async_get(door)
            ddev = getattr(dent, "device_id", None)
        except Exception:  # noqa: BLE001
            return True  # fail closed
        for lock in raw:
            try:
                lent = reg.async_get(lock)
            except Exception:  # noqa: BLE001
                return True
            if ddev and getattr(lent, "device_id", None) == ddev:
                st = self._hass.states.get(lock)
                if st is None or st.state != "unlocked":
                    return True  # locked, jammed or unknown = engaged
        return False

    def _evidence_present(self, signals: dict[str, Any]) -> bool:
        """Fail-safe minimum: in-car OR near-home evidence."""
        return (
            signals.get("in_car") == "on"
            or signals.get("phone_gps") in ("approach", "near", "home")
            or signals.get("house_ble") == "home"
        )

    @staticmethod
    def _prompt_evidence(signals: dict[str, Any]) -> bool:
        """The ask prompt's access-class rule (review G-HIGH-1, IDENTITY
        manual §5.5): a prompt never goes out on camera evidence alone;
        the PERSON's phone must place them (GPS approach / near / home, or
        house BLE home). The minimum-signal rule (``in_car`` by default)
        gates the AUTO open only: phone-only arrivals are asked, not opened."""
        return (
            signals.get("phone_gps") in ("approach", "near", "home")
            or signals.get("house_ble") == "home"
        )

    # Auto blockers that still leave the arrival PROMPTABLE: several
    # effective doors (T6, the operator picks) and the minimum-signal rule
    # (G-HIGH-1, phone-only). Any other blocker ends the evaluation.
    _PROMPTABLE_BLOCKERS = frozenset({"multi_door_person", "minimum_signal"})

    def open_blockers(self, person: str, door: str, mode: str,
                      rec: dict[str, Any] | None, *, key: str | None,
                      ignore_pending: bool = False) -> list[str]:
        """INV-G2. Empty = clear to open. Pure state reads (no await)."""
        from .. import arrival_approach as AA  # noqa: PLC0415
        from ..const import (  # noqa: PLC0415
            AUTO_OPEN_BLOCKED_HOUSE_STATES,
            AUTO_OPEN_EPISODE_MAX_S,
            AUTO_OPEN_POST_LOCKDOWN_BLOCK_MIN,
        )
        from .decision_calibration import ACTING_STATES  # noqa: PLC0415

        now = self._c.now()
        out: list[str] = []
        sc = self._c._sc
        if not self._c._sc_live():
            out.append("sc_not_running")
        if getattr(sc, "observation_mode", False):
            out.append("observation")
        if not self.enabled():
            out.append("auto_open_disabled")
        if person not in self.persons():
            out.append("not_allowlisted")
        # B2b (INV-C4): the door must be in the person's effective binding
        # (a subset of the configured doors).
        bound = self.effective_doors(person)
        if door not in bound:
            out.append("door_not_bound")
        if mode == "auto" and len(bound) > 1:
            out.append("multi_door_person")  # T6: auto needs exactly one door
        if not self._store_ok:
            out.append("store_unavailable")
        if key is not None:
            rec_k = self._opened.get(key)
            if rec_k is not None and not (ignore_pending and rec_k.get("state") == _PENDING):
                out.append("episode_already_opened")
        # INV-C2 across a restart: per-PERSON last open on any door.
        lastp_dt = self._stored_dt(self._last_open_person.get(person), "last_open_person")
        if lastp_dt is not None and not ignore_pending and (
            now - lastp_dt
        ).total_seconds() < AUTO_OPEN_EPISODE_MAX_S:
            out.append("recent_open_person")
        if mode == "auto":
            if self._setup_at is not None and (
                now - self._setup_at
            ).total_seconds() < AUTO_OPEN_EPISODE_MAX_S:
                out.append("boot_blackout")
            last_dt = self._stored_dt(self._last_open_at.get(door), "last_open_at")
            if last_dt is not None and not ignore_pending and (
                now - last_dt
            ).total_seconds() < AUTO_OPEN_EPISODE_MAX_S:
                out.append("recent_open")
            cal = self._calibrator()
            res = None
            if cal is None:
                out.append("no_calibrator")
            else:
                try:
                    res = cal.result(_DECISION_ID)
                except Exception:  # noqa: BLE001
                    res = None
                    out.append("calibrator_error")
            state = getattr(res, "state", None)
            if state not in ACTING_STATES:
                out.append(f"calibrator_{state}")
            thr = self.open_threshold(res) if res is not None else None
            if getattr(res, "threshold", None) is None or thr is None:
                out.append("no_threshold")
            if rec is None:
                out.append("no_confidence")
            else:
                if rec.get("table_version") != getattr(res, "table_version", object()):
                    out.append("table_version_mismatch")
                if thr is not None and float(rec.get("score", 0.0)) < thr:
                    out.append("score_below_threshold")
                if not AA.gate(rec.get("signals") or {}, self.required_signals()):
                    out.append("minimum_signal")
        elif mode == "prompt_yes":
            if rec is None or not AA.gate(rec.get("signals") or {}, self.required_signals()):
                if rec is None or not self._evidence_present(rec.get("signals") or {}):
                    out.append("no_evidence")
        elif mode == "fail_safe":
            if rec is None or not self._evidence_present(rec.get("signals") or {}):
                out.append("no_evidence")
        if self._house_state() in AUTO_OPEN_BLOCKED_HOUSE_STATES:
            out.append("house_state")
        if getattr(sc, "_active_alert", False):
            out.append("security_alert")
        lla = self._c.last_lockdown_at
        if lla is not None and (now - lla).total_seconds() < AUTO_OPEN_POST_LOCKDOWN_BLOCK_MIN * 60:
            out.append("recent_lockdown")
        if self._lockout_engaged(door):
            out.append("lockout_engaged")
        return out

    # --------------------------------------------------------------- record

    def _rec(self, person: str, door: str) -> dict[str, Any] | None:
        prod = self._producer()
        if prod is None:
            return None
        try:
            return prod.latest(person, door)
        except Exception:  # noqa: BLE001
            return None

    def _fresh_rec(self, person: str, door: str) -> dict[str, Any] | None:
        """For the fail-safe: the producer's live signals even outside a ring."""
        rec = self._rec(person, door)
        if rec is not None:
            return rec
        prod = self._producer()
        if prod is None:
            return None
        try:
            sig = prod.signals(person, door, self._c.now())
        except Exception:  # noqa: BLE001
            return None
        return {"score": None, "episode_hint": None, "signals": sig,
                "table_version": None, "groups_fired": []}

    @callback
    def _on_confidence(self, person: str, door: str) -> None:
        self._c.spawn(self.async_consider(person, door))

    async def async_consider(self, person: str, door: str) -> str | None:
        """D3 -> D4: auto-open, else the ask prompt."""
        rec = self._rec(person, door)
        if rec is None or person not in self.persons():
            return None
        if (rec.get("signals") or {}).get("in_car") == "on":
            self._last_in_car[person] = self._c.now()
        cal = self._calibrator()
        res = cal.result(_DECISION_ID) if cal is not None else None
        thr = self.open_threshold(res) if res is not None else None
        score = float(rec.get("score") or 0.0)
        key = self.ring_key(person, rec)  # INV-C2: one key per arrival, every door
        promptable = False
        if (
            thr is not None and score >= thr
            and getattr(res, "threshold", None) is not None
        ):
            outcome = await self._fire_open(person, door, "auto", rec, key)
            blockers = self._c.last_decision.get("blockers") or []
            if outcome != "blocked" or "episode_already_opened" in blockers:
                return outcome
            # T6 / G-HIGH-1: an auto open blocked ONLY by "several doors"
            # and/or the minimum-signal rule is still promptable (the
            # operator answers; a phone-only arrival is asked, never opened).
            promptable = bool(blockers) and set(blockers) <= self._PROMPTABLE_BLOCKERS
        ask = self.ask_threshold(res)
        if ask is None or score < ask or (thr is not None and score >= thr and not promptable):
            return None
        if key in self._prompted or key in self._opened:
            return None
        signals = rec.get("signals") or {}
        if not self._prompt_evidence(signals):
            return None  # camera-only (or nothing): no access prompt
        doors = [d for d in self.effective_doors(person)
                 if getattr(self._hass.states.get(d), "state", None) == "closed"]
        if door not in doors:
            return None
        if self.open_blockers(person, door, "prompt_yes", rec, key=None):
            return None
        self._prompted.add(key)
        hint = rec.get("episode_hint")
        if len(doors) > 1:
            # Reviews A2 / D-L3: several candidate doors = the prompt offers
            # the choice (one Yes per door + No); Yes names the door, the
            # person-wide ring key then refuses the others.
            for d in doors:
                self._prompt_hint[(person, d)] = hint
            self._send_door_choice(
                person, doors, verb="yes",
                title="Arriving?",
                message=(f"I think {self._c.person_name(person)} is arriving. True? "
                         "Pick the door to open."),
                location=f"garage_auto:prompt:{person}",
                with_no=True,
            )
            return "prompted"
        self._prompt_hint[(person, door)] = hint
        self._send_prompt(person, door, score)
        return "prompted"

    def _send_prompt(self, person: str, door: str, score: float) -> None:
        from ..const import GARAGE_ARRIVE_ACTION_PREFIX  # noqa: PLC0415

        nm = (self._hass.data.get(DOMAIN) or {}).get("notification_manager")
        if nm is None:
            return
        from .base import Severity  # noqa: PLC0415

        who = self._c.person_name(person)
        self._c.spawn(self._c._notify(
            nm, Severity.MEDIUM, "Arriving?",
            f"I think {who} is arriving. True? Yes opens {self._c._friendly(door)}.",
            "garage_arrival_prompt", f"garage_auto:prompt:{person}:{door}",
            actions=[
                {"action": f"{GARAGE_ARRIVE_ACTION_PREFIX}yes|{person}|{door}", "title": "Yes"},
                {"action": f"{GARAGE_ARRIVE_ACTION_PREFIX}no|{person}|{door}", "title": "No"},
            ],
        ))

    async def async_handle_action(self, action: str) -> str | None:
        """``URA_GARAGE_ARRIVE|yes|no|arriving|<person>|<door>``."""
        from ..const import GARAGE_ARRIVE_ACTION_PREFIX  # noqa: PLC0415

        if not isinstance(action, str) or not action.startswith(GARAGE_ARRIVE_ACTION_PREFIX):
            return None
        parts = action[len(GARAGE_ARRIVE_ACTION_PREFIX):].split("|")
        if len(parts) < 2:
            return None
        verb, person = parts[0], parts[1]
        door = parts[2] if len(parts) > 2 and parts[2] else None
        if verb == "arriving":
            return await self.async_im_arriving(person, door)
        if door is None:
            return None
        if verb not in ("yes", "no"):
            return None
        # D-L3: a tap counts only for a prompt URA actually sent; A-L3: it
        # labels only that prompted episode.
        if (person, door) not in self._prompt_hint:
            return "no_prompt"
        hint = self._prompt_hint.pop((person, door))
        # A multi-door prompt registered every offered door under the same
        # hint: one answer consumes them all (one label, one open).
        for k in [k for k, h in self._prompt_hint.items() if k[0] == person and h == hint]:
            self._prompt_hint.pop(k, None)
        cal = self._calibrator()
        now = self._c.now()
        kind = "prompt_no" if verb == "no" else "prompt_yes"
        if cal is not None:
            cal.note_outcome(_DECISION_ID, person, door, kind, now, episode_hint=hint)
        if verb == "no":
            return "labelled_no"
        rec = self._rec(person, door)
        key = f"{person}|{hint}"  # INV-C2: the prompted ring, every door
        return await self._fire_open(person, door, "prompt_yes", rec, key)

    async def async_im_arriving(self, person: str, door: str | None = None) -> str:
        """Operator amendment fail-safe: opens through the same gates minus
        the confidence threshold; its use is a labelled MISS. With no door
        named and several bound doors (T6): ONE message, one button per
        door (``arriving|<person>|<door>``); the first tap consumes the
        ring key, later taps are refused ``episode_already_opened``."""
        bound = self.effective_doors(person) if door is None else [door]
        if not bound:
            return "no_door"
        if door is None and len(bound) > 1:
            self._send_door_choice(person, bound)
            return "choose_door"
        from ..const import AUTO_OPEN_EPISODE_MAX_S  # noqa: PLC0415

        target = bound[0]
        cal = self._calibrator()
        now = self._c.now()
        rec = self._fresh_rec(person, target)
        sig = (rec or {}).get("signals") or {}
        tap = self.ring_key(person, rec)
        prev = self._failsafe_noted.get(tap)
        dup = prev is not None and (now - prev).total_seconds() < AUTO_OPEN_EPISODE_MAX_S
        # A-L2: one MISS per episode; D-L2: already home by BLE = no miss.
        if cal is not None and not dup and sig.get("house_ble") != "home":
            self._failsafe_noted[tap] = now
            cal.note_outcome(_DECISION_ID, person, target, "fail_safe_open", now)
        # B2b: the fail-safe writes the per-(person, ring) key too, so a
        # second door in the same arrival is refused. Outside a ring the
        # hint is None and the key is per tap (the per-person window holds).
        key = tap if (rec or {}).get("episode_hint") else None
        return await self._fire_open(person, target, "fail_safe", rec, key)

    def _send_door_choice(self, person: str, doors: list[str], *, verb: str = "arriving",
                          title: str = "Which garage?", message: str | None = None,
                          location: str | None = None, with_no: bool = False) -> None:
        """ONE message, one button per door (``<verb>|<person>|<door>``).
        The fail-safe uses ``arriving``; the multi-door ask prompt reuses it
        with ``yes`` buttons plus a No (reviews A2 / D-L3)."""
        nm = (self._hass.data.get(DOMAIN) or {}).get("notification_manager")
        if nm is None:
            return
        from ..const import GARAGE_ARRIVE_ACTION_PREFIX  # noqa: PLC0415
        from .base import Severity  # noqa: PLC0415

        actions = [
            {"action": f"{GARAGE_ARRIVE_ACTION_PREFIX}{verb}|{person}|{d}",
             "title": self._c._friendly(d)}
            for d in doors
        ]
        if with_no:
            actions.append({"action": f"{GARAGE_ARRIVE_ACTION_PREFIX}no|{person}|{doors[0]}",
                            "title": "No"})
        self._c.spawn(self._c._notify(
            nm, Severity.MEDIUM, title,
            message or f"Which door should URA open for {self._c.person_name(person)}?",
            "garage_arrival_prompt", location or f"garage_auto:choose_door:{person}",
            actions=actions,
        ))

    _bad_stamp_logged: set[str] = set()

    def _stored_dt(self, value: Any, field: str) -> datetime | None:
        """Review A8: a persisted stamp that does not parse is treated as
        absent (logged once per field), never raised on every evaluation."""
        if not isinstance(value, str):
            return None
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            if field not in self._bad_stamp_logged:
                self._bad_stamp_logged.add(field)
                _LOGGER.warning("Garage auto-open: corrupt stored %s %r ignored", field, value)
            return None

    # ----------------------------------------------------------------- open

    def _persist_payload(self) -> dict[str, Any]:
        now = self._c.now()
        keep = {}
        for k, v in self._opened.items():
            at = v.get("at")
            try:
                age = (now - datetime.fromisoformat(at)).total_seconds() if at else 0
            except ValueError:
                age = 0
            if age < 86400:
                keep[k] = v
        self._opened = keep
        return {"opened": keep, "last_open_at": dict(self._last_open_at),
                "last_open_person": dict(self._last_open_person),
                "leads": [list(x) for x in self._leads],
                # GARAGE-ONE-STEP-TURN-ON-1: additive fields.
                "phones_seen": {p: dict(v) for p, v in self._phones_seen.items()},
                "door_votes": {p: [list(x) for x in v] for p, v in self._door_votes.items()},
                "car_bt": {p: {n: dict(c) for n, c in v.items()}
                           for p, v in self._car_bt.items()},
                "setup_paged": {p: dict(v) for p, v in self._setup_paged.items()}}

    async def _fire_open(self, person: str, door: str, mode: str,
                         rec: dict[str, Any] | None, key: str | None) -> str:
        """INV-G2 gates -> write-ahead (awaited) -> the ONE helper."""
        reason = f"auto_open_{mode}"
        blockers = self.open_blockers(person, door, mode, rec, key=key)
        if blockers:
            if blockers == ["observation"] or (
                "observation" in blockers and len(blockers) == 1
            ):
                return self._c._decide(door, "open_cover", reason, OBSERVATION)
            return self._c._decide(door, "open_cover", reason, "blocked", blockers=blockers)
        now = self._c.now()
        wkey = key or f"{mode}|{person}|{door}|{now.isoformat()}"
        self._opened[wkey] = {"state": _PENDING, "at": now.isoformat(), "door": door,
                              "person": person, "mode": mode}
        prev_last = self._last_open_at.get(door)
        prev_person = self._last_open_person.get(person)
        self._last_open_at[door] = now.isoformat()
        self._last_open_person[person] = now.isoformat()  # INV-C2, persisted
        try:
            await self._get_store().async_save(self._persist_payload())  # write-ahead
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Garage auto-open: write-ahead save failed; no open",
                            exc_info=True)
            self._opened.pop(wkey, None)
            if prev_last is None:
                self._last_open_at.pop(door, None)
            else:
                self._last_open_at[door] = prev_last
            if prev_person is None:
                self._last_open_person.pop(person, None)
            else:
                self._last_open_person[person] = prev_person
            return self._c._decide(door, "open_cover", reason, "store_save_failed")

        def _recheck() -> list[str]:
            # INV-G2: re-read the LIVE confidence record, not the one captured
            # before the write-ahead await (an auto open needs it current).
            live = self._rec(person, door) if mode == "auto" else rec
            return self.open_blockers(person, door, mode, live, key=wkey,
                                      ignore_pending=True)

        outcome = await self._c._issue_garage_command(
            door, "open_cover", reason, open_check=_recheck
        )
        if outcome != SENT:
            # Not sent: the pending entry stays (a pending on boot = opened);
            # the episode never retries an open (once per episode). The
            # per-person window is for SENT opens only, so the write-ahead
            # stamp is rolled back in memory AND re-saved (review B-L1: a
            # restart inside the window must not block this person).
            if prev_person is None:
                self._last_open_person.pop(person, None)
            else:
                self._last_open_person[person] = prev_person
            try:
                self._get_store().async_delay_save(self._persist_payload, 1)
            except Exception:  # noqa: BLE001
                pass
            return outcome
        self._opened[wkey]["state"] = _DONE
        try:
            self._get_store().async_delay_save(self._persist_payload, 1)
        except Exception:  # noqa: BLE001
            pass
        self._after_open(person, door, mode, rec, now)
        return outcome

    def _after_open(self, person: str, door: str, mode: str,
                    rec: dict[str, Any] | None, now: datetime) -> None:
        from ..const import AUTO_OPEN_CONFIRM_S, AUTO_OPEN_SWEEP_HOLDOFF_S  # noqa: PLC0415

        c = self._c
        c._holdoff_until[door] = now + timedelta(seconds=AUTO_OPEN_SWEEP_HOLDOFF_S)
        c._holdoff_kind[door] = "auto_open"
        c._opened_at[door] = now
        self.last_open = {
            "door": door, "person": person, "mode": mode, "at": now.isoformat(),
            "score": (rec or {}).get("score"),
            "episode_hint": (rec or {}).get("episode_hint"),
            "table_version": (rec or {}).get("table_version"),
            "signals": dict((rec or {}).get("signals") or {}),
        }
        self.diag.append(dict(self.last_open))
        cal = self._calibrator()
        # Only an AUTO open marks an episode acted (C3/C6). The prompt Yes and
        # the fail-safe already carry their own human label.
        if mode == "auto" and cal is not None and rec is not None and rec.get("signals"):
            try:
                cal.evaluate(_DECISION_ID, person, door, now, rec["signals"],
                             table_version=rec.get("table_version"), acted=True,
                             episode_hint=rec.get("episode_hint"))
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Garage auto-open: acted evaluate failed", exc_info=True)
        self._cancel_watch(door)
        self._start_lead_watch(person, door, now)
        confirm = self.confirm_entities()
        if confirm:
            @callback
            def _on_confirm(event: Any) -> None:
                new = (event.data or {}).get("new_state")
                if getattr(new, "state", None) != "on":
                    return
                if (c.now() - now).total_seconds() > AUTO_OPEN_CONFIRM_S:
                    return
                self._note_arrival(door, c.now())  # B2f: a confirm is arrival evidence
                self._cancel_watch(door)
                if cal is not None:
                    cal.note_outcome(_DECISION_ID, person, door, "confirm", c.now())

            self._confirm_unsubs[door] = c._track_state(self._hass, confirm, _on_confirm)
        self._watch_entry(person, door, now, confirm)
        no_entry = self.no_entry_s()
        # A-H1: without a confirm entity "no entry" is unknowable, so no
        # close and no FALSE label; the episode ends `unconfirmed` and the
        # unconfirmed-share page asks for a confirm entity.
        if no_entry > 0 and confirm:
            @callback
            def _due(_now: Any = None) -> None:
                c.spawn(self.async_no_entry(person, door))

            self._timers.setdefault(door, []).append(c._call_later(self._hass, no_entry, _due))

    def _watch_entry(self, person: str, door: str, opened: datetime,
                     confirm: list[str]) -> None:
        """A-H2: entry evidence after the open (garage occupancy, a vehicle,
        a confirm entity, the person's house BLE turning home) marks the
        acted episode, so the driver closing the door behind them is not a
        reversal. Ends with the reversal window."""
        from ..const import GARAGE_OPEN_REVERSAL_WINDOW_S  # noqa: PLC0415

        c = self._c
        inputs = c.door_inputs(door)
        # garage_vehicle (interior, incl. the in-bay laser) = the car came in.
        ents = {*inputs.inputs, *inputs.garage_vehicle, *confirm}
        prod = self._producer()
        if prod is not None:
            try:
                ents.update((prod.resolve(person) or {}).get("ble") or [])
            except Exception:  # noqa: BLE001
                pass
        if not ents:
            return

        @callback
        def _on_entry(event: Any) -> None:
            new = getattr((event.data or {}).get("new_state"), "state", None)
            if new not in _ENTRY_STATES:
                return
            if (c.now() - opened).total_seconds() > GARAGE_OPEN_REVERSAL_WINDOW_S:
                return
            self._note_arrival(door, c.now())  # B2f: first entry evidence
            cal = self._calibrator()
            if cal is not None:
                cal.note_outcome(_DECISION_ID, person, door, "entry", c.now())

        self._entry_unsubs[door] = c._track_state(self._hass, sorted(ents), _on_entry)

    # ------------------------------------------------------------- B2f lead

    def _start_lead_watch(self, person: str, door: str, now: datetime) -> None:
        """After a URA open: stamp ``door_open_at`` when the cover reaches
        ``open``; ``arrival_at`` = the first of a garage-vehicle edge, the
        person's home edge or entry evidence; ``lead_s = arrival_at -
        door_open_at`` (>= 0: the door was open before the car)."""
        from ..const import GARAGE_OPEN_REVERSAL_WINDOW_S  # noqa: PLC0415

        c = self._c
        old = self._lead_watch.pop(door, None)
        if old is not None and old.get("unsub") is not None:
            try:
                old["unsub"]()
            except Exception:  # noqa: BLE001
                pass
        rec: dict[str, Any] = {"person": person, "door_open_at": None,
                               "arrival_at": None, "opened": now, "unsub": None}
        st = self._hass.states.get(door)
        if st is not None and st.state == "open":
            rec["door_open_at"] = now

        @callback
        def _on_door(event: Any) -> None:
            new = getattr((event.data or {}).get("new_state"), "state", None)
            if new != "open" or rec["door_open_at"] is not None:
                return
            if (c.now() - now).total_seconds() > GARAGE_OPEN_REVERSAL_WINDOW_S:
                return
            rec["door_open_at"] = c.now()
            self._finish_lead(door)

        rec["unsub"] = c._track_state(self._hass, [door], _on_door)
        self._lead_watch[door] = rec

    def _expire_lead_watches(self, now: datetime) -> None:
        """Review B-L2: a lead watch that saw no arrival evidence inside the
        reversal window is dropped from the tick (its door listener is
        cancelled), not left until the next open on that door."""
        from ..const import GARAGE_OPEN_REVERSAL_WINDOW_S  # noqa: PLC0415

        for door, rec in list(self._lead_watch.items()):
            opened = rec.get("opened")
            if opened is None or (now - opened).total_seconds() <= GARAGE_OPEN_REVERSAL_WINDOW_S:
                continue
            self._lead_watch.pop(door, None)
            if rec.get("unsub") is not None:
                try:
                    rec["unsub"]()
                except Exception:  # noqa: BLE001
                    pass

    def _note_arrival(self, door: str, at: datetime) -> None:
        rec = self._lead_watch.get(door)
        if rec is None or rec.get("arrival_at") is not None:
            return
        rec["arrival_at"] = at
        self._finish_lead(door)

    def _finish_lead(self, door: str) -> None:
        rec = self._lead_watch.get(door)
        if rec is None or rec.get("door_open_at") is None or rec.get("arrival_at") is None:
            return
        self._lead_watch.pop(door, None)
        if rec.get("unsub") is not None:
            try:
                rec["unsub"]()
            except Exception:  # noqa: BLE001
                pass
        lead_s = round((rec["arrival_at"] - rec["door_open_at"]).total_seconds(), 1)
        entry = (rec["person"], door, lead_s, rec["arrival_at"].isoformat())
        self._leads.append(entry)
        if self.last_open.get("door") == door:
            self.last_open["lead_s"] = lead_s
        if self.diag and self.diag[-1].get("door") == door:
            self.diag[-1]["lead_s"] = lead_s
        try:
            self._get_store().async_delay_save(self._persist_payload, 1)
        except Exception:  # noqa: BLE001
            pass
        decision_logger = getattr(self._c._sc, "decision_logger", None)
        if decision_logger is not None:
            try:
                from .coordinator_diagnostics import DecisionLog  # noqa: PLC0415

                res = decision_logger.log_decision(DecisionLog(
                    timestamp=self._c.now(), coordinator_id="security",
                    decision_type="garage_open_lead", scope="house",
                    situation_classified="arrival", urgency=10, confidence=1.0,
                    context={"door": door, "person": rec["person"], "lead_s": lead_s},
                    action={"service": "none", "entity_id": door},
                    devices_commanded=[],
                ))
                if asyncio.iscoroutine(res):
                    self._c.spawn(res)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Garage auto-open: lead decision log failed", exc_info=True)

    def note_car_entry(self, door: str, at: datetime) -> None:
        """Car-count build: the in-garage camera saw a car move after a URA
        open of ``door``: arrival evidence (B2f lead) and the calibrator
        ``entry`` flag. Both idempotent with :meth:`_watch_entry`; a label,
        never an open (INV-MC a)."""
        person = (self._lead_watch.get(door) or {}).get("person")
        if person is None and self.last_open.get("door") == door:
            person = self.last_open.get("person")
        self._note_arrival(door, at)
        cal = self._calibrator()
        if cal is not None and person is not None:
            cal.note_outcome(_DECISION_ID, person, door, "entry", at)

    def resident_home_edge_between(self, start: datetime, end: datetime) -> bool:
        """Car-count build: a scored resident's home edge in [start, end]
        (read of ``_home_edges``, fed by :meth:`note_home_edge`)."""
        scored = self._scored_persons()
        return any(
            p in scored and start <= at <= end for p, at in self._home_edges.items()
        )

    def lead_share(self, now: datetime) -> tuple[int, float | None, dict[str, float]]:
        """(acted opens in the window, share with lead_s >= 0, per-person share)."""
        from ..const import GARAGE_LEAD_WINDOW_D  # noqa: PLC0415

        cutoff = now - timedelta(days=GARAGE_LEAD_WINDOW_D)
        rows = []
        for item in self._leads:
            try:
                person, _door, lead_s, at = item
                at_dt = datetime.fromisoformat(at)
            except (TypeError, ValueError):
                continue
            if at_dt >= cutoff:
                rows.append((person, float(lead_s)))
        if not rows:
            return 0, None, {}
        per: dict[str, list[float]] = {}
        for person, lead_s in rows:
            per.setdefault(person, []).append(lead_s)
        share = sum(1 for _p, l in rows if l >= 0) / len(rows)
        return len(rows), share, {
            p: sum(1 for l in ls if l >= 0) / len(ls) for p, ls in per.items()
        }

    def _cancel_watch(self, door: str) -> None:
        for u in self._timers.pop(door, []):
            try:
                u()
            except Exception:  # noqa: BLE001
                pass
        for store in (self._confirm_unsubs, self._entry_unsubs):
            u = store.pop(door, None)
            if u is not None:
                try:
                    u()
                except Exception:  # noqa: BLE001
                    pass

    async def async_no_entry(self, person: str, door: str) -> str:
        """No confirm within AUTO_OPEN_NO_ENTRY_S: close if INV-G3 is clear
        (every such close is a labelled false open) and page; else page."""
        c = self._c
        self._cancel_watch(door)
        st = self._hass.states.get(door)
        if st is None or st.state != "open":
            return "not_open"
        outcome = await c.request_close(door, "no_entry", no_entry=True)
        cal = self._calibrator()
        nm = (self._hass.data.get(DOMAIN) or {}).get("notification_manager")
        from .base import Severity  # noqa: PLC0415

        if outcome in (SENT, OBSERVATION):
            if outcome == SENT and cal is not None:
                cal.note_outcome(_DECISION_ID, person, door, "reversal", c.now())
            if nm is not None:
                c.spawn(c._notify(
                    nm, Severity.HIGH, f"Closed {c._friendly(door)}: nobody came in",
                    f"URA opened {c._friendly(door)} for {c.person_name(person)} and "
                    "saw no entry, so it closed it again.",
                    "garage_false_open", f"garage_auto:no_entry:{door}",
                ))
        elif nm is not None:
            c.spawn(c._notify(
                nm, Severity.HIGH, f"{c._friendly(door)} open: no entry seen",
                f"URA opened {c._friendly(door)} for {c.person_name(person)}, saw no "
                f"entry, and cannot close it safely ({c.last_decision.get('blockers') or outcome}).",
                "garage_false_open", f"garage_auto:no_entry:{door}",
            ))
        return outcome

    # ---------------------------------------------------------- trip-wires

    def note_manual_open(self, door: str, now: datetime) -> None:
        self._manual_opens.append((door, now))
        self.note_door_pairing(door=door, now=now)
        scored = self._scored_persons()
        for p, at in self._home_edges.items():
            if p in scored and 0 <= (now - at).total_seconds() <= GARAGE_PAIR_EDGE_BEFORE_OPEN_S:
                self._arrivals.append(now)
                return

    def note_home_edge(self, person: str, now: datetime) -> None:
        self._home_edges[person] = now
        self.note_door_pairing(person=person, now=now)
        # B2f: the person's home edge is arrival evidence for a URA-opened door.
        for door, rec in list(self._lead_watch.items()):
            if rec.get("person") == person:
                self._note_arrival(door, now)
        if person not in self._scored_persons():
            return
        for _door, at in reversed(self._manual_opens):
            if 0 <= (now - at).total_seconds() <= GARAGE_PAIR_OPEN_BEFORE_EDGE_S:
                self._arrivals.append(now)
                return

    # ------------------------------------- GARAGE-ONE-STEP-TURN-ON-1 learning

    def _load_learned(self, raw: dict[str, Any]) -> None:
        """Additive Store fields; a malformed field loads empty."""
        def _dd(v: Any) -> dict:
            return v if isinstance(v, dict) else {}

        self._phones_seen = {p: {t: s for t, s in _dd(v).items() if isinstance(s, str)}
                             for p, v in _dd(raw.get("phones_seen")).items()}
        self._door_votes = {
            p: [list(x) for x in v if isinstance(x, (list, tuple)) and len(x) == 2]
            for p, v in _dd(raw.get("door_votes")).items() if isinstance(v, list)
        }
        self._car_bt = {p: {n: {"arr": int(_dd(cnt).get("arr") or 0),
                                "at": _dd(cnt).get("at") if isinstance(_dd(cnt).get("at"), str)
                                else None}
                            for n, cnt in _dd(v).items()
                            if isinstance(_dd(cnt).get("arr"), int)}
                        for p, v in _dd(raw.get("car_bt")).items()}
        self._setup_paged = {p: {r: s for r, s in _dd(v).items() if isinstance(s, str)}
                             for p, v in _dd(raw.get("setup_paged")).items()}
        # B-L1: the trip-wire's last-vote clock survives a restart.
        for p, votes in self._door_votes.items():
            ats = [self._stored_dt(v[1], "door_votes") for v in votes]
            ats = [a for a in ats if a is not None]
            if ats:
                self._door_vote_at[p] = max(ats)

    def _save_soon(self) -> None:
        if not self._store_ok:
            return  # B-M1: never overwrite an unreadable Store (fail closed)
        try:
            self._get_store().async_delay_save(self._persist_payload, 1)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Garage auto-open: learned save failed", exc_info=True)

    def learned_for(self, person: str) -> dict[str, Any]:
        """What the derivation reads for one person (``garage_derive``)."""
        return {"phones_seen": dict(self._phones_seen.get(person) or {}),
                "door_votes": list(self._door_votes.get(person) or []),
                "car_bt": dict(self._car_bt.get(person) or {})}

    def note_phones_seen(self, person: str, fixed: dict[str, str]) -> None:
        """Sticky phones (D1.1): remember each phone's last fix. Saved only
        when a stamp is new or older than GARAGE_INPUT_RESOLVE_TTL_S."""
        mine = self._phones_seen.setdefault(person, {})
        dirty = False
        for tid, iso in (fixed or {}).items():
            prev = self._stored_dt(mine.get(tid), "phones_seen")
            cur = self._stored_dt(iso, "phones_seen")
            if cur is None:
                continue
            if prev is None or (cur - prev).total_seconds() >= GARAGE_INPUT_RESOLVE_TTL_S:
                mine[tid] = iso
                dirty = True
        if dirty:
            self._save_soon()

    def _edge_is_stale(self, person: str) -> bool:
        from ..arrival_edges import stale_source_arrival  # noqa: PLC0415
        from ..const import LOCK_ARRIVAL_STALE_SOURCE_S  # noqa: PLC0415

        try:
            return bool(stale_source_arrival(
                self._hass.states.get, person, LOCK_ARRIVAL_STALE_SOURCE_S))
        except Exception:  # noqa: BLE001
            return True  # fail closed: an unreadable edge casts no vote

    def note_door_pairing(self, *, now: datetime, door: str | None = None,
                          person: str | None = None) -> None:
        """D1.5 / §4.1: record a resident home edge or a manual open. The
        vote is decided by :meth:`_finalize_door_votes` once the open's
        pairing window has closed."""
        from .security_lock_regime import is_resident  # noqa: PLC0415

        if person is not None:
            if not is_resident(person, self._cfg()):
                return
            # A stale-source edge is recorded: it makes the open ambiguous.
            self._pair_edges.append((person, now, self._edge_is_stale(person)))
        elif door is not None:
            self._pending_opens.append((door, now))
        self._finalize_door_votes(now)

    def _finalize_door_votes(self, now: datetime) -> None:
        """A door vote needs EXACTLY one resident home edge paired with
        EXACTLY one door's manual open (edge <= GARAGE_PAIR_EDGE_BEFORE_OPEN_S
        before the open, or the open <= GARAGE_PAIR_OPEN_BEFORE_EDGE_S before
        the edge), that edge non-stale, and no other door opened within
        GARAGE_PAIR_EDGE_BEFORE_OPEN_S. A stale edge in the window (another
        resident whose signal was excluded) makes it ambiguous: no vote."""
        settle = max(GARAGE_PAIR_EDGE_BEFORE_OPEN_S, GARAGE_PAIR_OPEN_BEFORE_EDGE_S)
        keep: deque = deque(maxlen=self._pending_opens.maxlen)
        for o_door, o_at in self._pending_opens:
            if (now - o_at).total_seconds() < settle:
                keep.append((o_door, o_at))
                continue
            paired = {(p, st) for p, at, st in self._pair_edges
                      if 0 <= (o_at - at).total_seconds() <= GARAGE_PAIR_EDGE_BEFORE_OPEN_S
                      or 0 <= (at - o_at).total_seconds() <= GARAGE_PAIR_OPEN_BEFORE_EDGE_S}
            for p in {p for p, st in paired if not st}:
                arr = self._person_arrivals.setdefault(p, deque(maxlen=50))
                if not arr or arr[-1] != o_at:
                    arr.append(o_at)
            other = any(d != o_door and abs((t - o_at).total_seconds()) <= GARAGE_PAIR_EDGE_BEFORE_OPEN_S
                        for d, t in self._manual_opens)
            persons = {p for p, _st in paired}
            if len(persons) == 1 and not any(st for _p, st in paired) and not other:
                self._cast_vote(next(iter(persons)), o_door, o_at, now)
        self._pending_opens = keep

    def _cast_vote(self, person: str, door: str, open_at: datetime, now: datetime) -> None:
        from ..const import GARAGE_DOOR_LEARN_KEEP  # noqa: PLC0415

        votes = self._door_votes.setdefault(person, [])
        votes.append([door, open_at.isoformat()])
        del votes[:-GARAGE_DOOR_LEARN_KEEP]
        self._door_vote_at[person] = now
        self._learn_car_bt_arrival(person, now)
        self._save_soon()

    def _bt_sensors(self, person: str) -> list[str]:
        prod = self._producer()
        d = None
        if prod is not None:
            try:
                d = prod.derived(person)
            except Exception:  # noqa: BLE001
                d = None
        return list(getattr(d, "bt_sensors", None) or [])

    def _bt_names(self, person: str) -> set[str]:
        from ..arrival_approach import bt_connected_names  # noqa: PLC0415

        names: set[str] = set()
        for eid in self._bt_sensors(person):
            st = self._hass.states.get(eid)
            names.update(bt_connected_names(getattr(st, "attributes", None)) or [])
        return names

    def _learn_car_bt_arrival(self, person: str, now: datetime) -> None:
        """§4.2 (pick only): each name connected at a voted arrival counts
        once and is stamped; names unseen for GARAGE_CAR_BT_CANDIDATE_DECAY_D
        are dropped (bounded counters). Never binds (garage_derive)."""
        from ..const import (  # noqa: PLC0415
            GARAGE_CAR_BT_CANDIDATE_DECAY_D,
            GARAGE_CAR_BT_LEARN_MIN,
        )

        if GARAGE_CAR_BT_LEARN_MIN <= 0:
            return
        mine = self._car_bt.setdefault(person, {})
        for name in self._bt_names(person):
            c = mine.setdefault(name, {"arr": 0, "at": None})
            c["arr"] = int(c.get("arr") or 0) + 1
            c["at"] = now.isoformat()
        cut = now - timedelta(days=GARAGE_CAR_BT_CANDIDATE_DECAY_D)
        for name in list(mine):
            at = self._stored_dt(mine[name].get("at"), "car_bt")
            if at is None or at < cut:
                mine.pop(name, None)

    def setup_rows(self) -> dict[str, dict[str, Any]]:
        """Per allowlisted person: status, reason, line and the derived
        values (D2.4 snapshot attribute, the form summary, the setup page)."""
        from .. import garage_derive as GD  # noqa: PLC0415

        from dataclasses import replace  # noqa: PLC0415

        prod = self._producer()
        out: dict[str, dict[str, Any]] = {}
        for p in self.persons():
            d = None
            if prod is not None:
                try:
                    d = prod.derived(p)
                except Exception:  # noqa: BLE001
                    d = None
            if d is None:
                # A-2 / B-M2: the producer is absent or has not resolved this
                # person yet: unknown, shown as pending, never paged (no
                # health item, so page_reasons is empty).
                d = GD.DerivedInputs(person=p)
                out[p] = {"line": f"{self._c.person_name(p)}: pending", "status": "pending",
                          "reason": None, "doors": [], "doors_source": GD.SRC_NONE,
                          "phones": [], "in_car": [], "in_car_source": GD.SRC_NONE,
                          "car_bt": [], "car_bt_candidates": [], "health": [],
                          "_derived": d}
                continue
            # B-L3: never mutate the producer's cached value.
            d = replace(d, doors=self.effective_doors(p))
            status, reason = GD.setup_status(d, required=self.required_signals())
            out[p] = {
                "line": GD.summary_line(self._hass, d, status, reason, self._c._friendly),
                "status": status, "reason": reason,
                "doors": list(d.doors)[:5], "doors_source": d.doors_source,
                "phones": list(d.phones)[:5], "in_car": list(d.in_car)[:5],
                "in_car_source": d.in_car_source, "car_bt": list(d.car_bt)[:5],
                "car_bt_candidates": list(d.car_bt_candidates)[:5],
                "health": list(d.health)[:5],
                "_derived": d,
            }
        return out

    def _setup_page(self, person: str, reason: str, text: str, now: datetime) -> bool:
        """D2.5: one page per person per reason per GARAGE_SETUP_PAGE_D,
        persisted in the Store (survives restarts; NOT ``_page_once``)."""
        from ..const import GARAGE_SETUP_PAGE_D  # noqa: PLC0415

        mine = self._setup_paged.setdefault(person, {})
        last = self._stored_dt(mine.get(reason), "setup_paged")
        if last is not None and (now - last).total_seconds() < GARAGE_SETUP_PAGE_D * 86400:
            return False
        nm = (self._hass.data.get(DOMAIN) or {}).get("notification_manager")
        if nm is None:
            return False  # not sent = not stamped: a real page is never hidden
        from .base import Severity  # noqa: PLC0415

        # HIGH: MEDIUM reaches no NM channel under the live config (companion
        # is HIGH+; HVAC state-of-play, S10 latch entry 2026-10-16; review B-L6).
        self._c.spawn(self._c._notify(
            nm, Severity.HIGH, "Garage auto-open setup",
            f"{self._c.person_name(person)}: {text}",
            "garage_auto_readiness", f"garage_auto:setup:{reason}:{person}",
        ))
        mine[reason] = now.isoformat()
        self._save_soon()
        return True

    def _setup_tick(self, now: datetime) -> None:
        """INV-O4: page each allowlisted person's phone-side setup gaps and
        the §5 zero-fire trip-wires (no page while no door is configured)."""
        from .. import garage_derive as GD  # noqa: PLC0415
        from ..const import (  # noqa: PLC0415
            GARAGE_TRIPWIRE_MIN_ARRIVALS,
            GARAGE_TRIPWIRE_WINDOW_D,
        )

        from ..const import GARAGE_SETUP_PAGE_BOOT_GRACE_S  # noqa: PLC0415

        if not self._c._doors:
            return
        if self._setup_first_tick is None:
            self._setup_first_tick = now
        if (now - self._setup_first_tick).total_seconds() < GARAGE_SETUP_PAGE_BOOT_GRACE_S:
            return  # A-2 / B-M2 boot grace
        cutoff = now - timedelta(days=GARAGE_TRIPWIRE_WINDOW_D)
        for p, row in self.setup_rows().items():
            d = row["_derived"]
            for reason in GD.page_reasons(d, row["status"], row["reason"]):
                self._setup_page(p, reason, GD.reason_text(reason), now)
            arrivals = sum(1 for t in self._person_arrivals.get(p, ()) if t >= cutoff)
            if arrivals < GARAGE_TRIPWIRE_MIN_ARRIVALS:
                continue
            vote_at = self._door_vote_at.get(p)
            if (len(self._c._doors) > 1 and d.doors_source != GD.SRC_EXPLICIT
                    and (vote_at is None or vote_at < cutoff)):
                self._setup_page(p, "tripwire_door",
                                 f"{arrivals} arrivals and no door learned", now)
            last_car = self._last_in_car.get(p)
            if d.in_car and d.in_car_source != GD.SRC_EXPLICIT and (
                    last_car is None or last_car < cutoff):
                self._setup_page(p, "tripwire_in_car",
                                 f"{arrivals} arrivals and the phone never read in-car", now)

    def tick(self, now: datetime) -> None:
        from .. import arrival_approach as AA  # noqa: PLC0415
        from ..const import (  # noqa: PLC0415
            GARAGE_LEAD_TARGET_SHARE,
            GARAGE_LEGACY_REQUIRED_SIGNALS,
            GARAGE_READINESS_NAG_D,
            GARAGE_TRIPWIRE_MIN_ARRIVALS,
        )

        if not self._registered:
            self.register_decision()
        self._expire_lead_watches(now)
        # GARAGE-ONE-STEP-TURN-ON-1: settled door votes + setup pages.
        self._finalize_door_votes(now)
        self._setup_tick(now)
        cutoff = now - timedelta(days=GARAGE_TRIPWIRE_WINDOW_D)
        arrivals = sum(1 for at in self._arrivals if at >= cutoff)
        prod = self._producer()
        last_eval = getattr(prod, "last_eval_at", None) if prod is not None else None
        if arrivals >= GARAGE_TRIPWIRE_MIN_ARRIVALS and (last_eval is None or last_eval < cutoff):
            self._c._page_once(
                "tripwire_d3", "Arrival confidence is silent",
                f"{arrivals} garage arrivals by residents in "
                f"{GARAGE_TRIPWIRE_WINDOW_D} days and the arrival producer scored "
                "none of them. Check the phone trackers.",
                hazard="garage_auto_tripwire", location="garage_auto:tripwire_d3",
            )
        # B1e: a stored legacy requirement fails closed (unknown name) and
        # pages once a day until the Security form is re-saved.
        legacy = [s for s in self.required_signals()
                  if s in GARAGE_LEGACY_REQUIRED_SIGNALS or s not in AA.SIGNAL_SCHEMA]
        if legacy:
            self._c._page_once(
                "legacy_required_signal", "Re-save the garage open settings",
                f"The garage auto-open required evidence still lists {', '.join(legacy)}, "
                "which no longer exists, so URA cannot auto-open. Open the Security "
                "settings and save them again.",
                hazard="garage_auto_config", location="garage_auto:legacy_required",
            )
        # B2f trip-wire 3 (T11): lead share below target over the window.
        if GARAGE_LEAD_TARGET_SHARE > 0:
            n, share, per = self.lead_share(now)
            if n >= GARAGE_TRIPWIRE_MIN_ARRIVALS and share is not None and share < GARAGE_LEAD_TARGET_SHARE:
                detail = ", ".join(
                    f"{self._c.person_name(p)} {s:.0%}" for p, s in sorted(per.items())
                )
                self._c._page_once(
                    "tripwire_lead", "Garage opens too late",
                    f"Only {share:.0%} of {n} URA garage opens had the door open before "
                    f"the car arrived (target {GARAGE_LEAD_TARGET_SHARE:.0%}): {detail}. "
                    "Check phone location cadence (High Accuracy ring, iCloud3, zones).",
                    hazard="garage_auto_tripwire", location="garage_auto:tripwire_lead",
                )
        if "in_car" in self.required_signals() and self._setup_at is not None:
            for p in self.persons():
                since = self._last_in_car.get(p, self._setup_at)
                if (now - since).total_seconds() > GARAGE_READINESS_NAG_D * 86400:
                    self._c._page_once(
                        f"readiness:{p}", "Garage auto-open not ready",
                        f"{self._c.person_name(p)} has shown no in-car evidence in "
                        f"{GARAGE_READINESS_NAG_D} days, so URA can never auto-open "
                        "for them. Set up the phone's car Bluetooth / CarPlay / "
                        "Shortcut entity.",
                        hazard="garage_auto_readiness",
                        location=f"garage_auto:readiness:{p}",
                    )

    def snapshot(self) -> dict[str, Any]:
        return {
            "garage_auto_open_enabled": self.enabled(),
            "garage_auto_open_persons": self.persons(),
            "garage_auto_open_store_ok": self._store_ok,
            "garage_auto_open_last": dict(self.last_open),
            "garage_auto_open_prompted": len(self._prompted),
            "garage_auto_open_bindings": {
                p: self.effective_doors(p) for p in self.persons()
            },
            "garage_auto_open_threshold_source": self._threshold_source_now(),
            "garage_auto_open_leads": [list(x) for x in list(self._leads)[-10:]],
            "garage_auto_open_setup": self.setup_snapshot(),
        }

    def setup_snapshot(self) -> dict[str, Any]:
        """D2.4: the per-person setup rows (display only, max 8 persons)."""
        try:
            rows = self.setup_rows()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Garage auto-open: setup rows failed", exc_info=True)
            return {}
        return {p: {k: v for k, v in r.items() if k != "_derived"}
                for p, r in list(rows.items())[:8]}
