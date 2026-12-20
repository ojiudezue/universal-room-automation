"""GARAGE-ARRIVE-DEPART-AUTO-1 D3: per-person arrival-confidence producer.

Plan: ``docs/planning/PLANNING_garage_arrive_depart.md`` rev 2 §5 D3, §4.2.

Identity model: this module PRODUCES an F5-class graded fact ("P's car is
arriving at door D", a probability) and CONSUMES F1 (``person.*`` state,
the person's own device_trackers). It acts on nothing: it does not emit
``SIGNAL_PERSON_ARRIVING`` (whose consumers are the lockout P2 and HVAC), it
calls no service. Its one access consumer is Security's AutoOpenController
(D4), where the policy (threshold, minimum signal, gates) lives. The
calibrator records every evaluation (seam C3).

Evidence groups (INV-G5: at most ONE contribution per group per episode):

* ``phone_gps`` - the person's GPS device_trackers (registry ``platform`` not
  in ``GARAGE_GPS_SKIPPED_PLATFORMS``; pick Q4 skips iCloud3). The strongest
  state across the person's GPS devices is the ONE value, so a second tracker
  becoming ``person.source`` can never add a second contribution. Distance is
  computed from the fix to the HA home location; the approach state comes
  from the CLOSING speed between successive fixes (no ``speed`` attribute
  unit is assumed). Places / proximity re-read the same fix and add nothing.
* ``in_car`` - ``CONF_PERSON_IN_CAR_ENTITIES`` assigned to the person by
  registry device (the entity's device is one of the person's tracker
  devices) or an explicit ``{person: [entities]}`` mapping.
* ``house_ble`` - the person's device_trackers on a BLE platform
  (``GARAGE_BLE_TRACKER_PLATFORMS``), resolved by registry ``platform``.
* ``camera_vehicle`` - the door's garage camera vehicle legs (registry,
  via the camera resolver in GarageAutoController). No identity: corroborates.

Pure helpers at the top; ``ArrivalApproachProducer`` is the stateful wiring.
"""

from __future__ import annotations

import logging
import math
import uuid
from datetime import datetime, timedelta
from typing import Any, Callable

from homeassistant.core import callback

from .const import (
    AUTO_OPEN_APPROACH_RADIUS_M,
    AUTO_OPEN_CLOSING_SPEED_MAX_AGE_S,
    AUTO_OPEN_EPISODE_CLOSE_S,
    AUTO_OPEN_EPISODE_MAX_S,
    AUTO_OPEN_MIN_AWAY_MIN,
    AUTO_OPEN_MIN_SPEED_KMH,
    AUTO_OPEN_NEAR_M,
    AUTO_OPEN_VEHICLE_RECENT_S,
    CONF_AUTO_OPEN_APPROACH_RADIUS_M,
    CONF_ENTRY_TYPE,
    CONF_PERSON_IN_CAR_ENTITIES,
    CONF_SECURITY_AUTO_OPEN_PERSONS,
    CONF_SECURITY_GARAGE_ENTITIES,
    DOMAIN,
    ENTRY_TYPE_COORDINATOR_MANAGER,
    GARAGE_BLE_TRACKER_PLATFORMS,
    GARAGE_GPS_SKIPPED_PLATFORMS,
    GARAGE_IN_CAR_ON_STATES,
    GARAGE_INPUT_RESOLVE_TTL_S,
)
from .domain_coordinators.decision_calibration import naive_bayes_score

_LOGGER = logging.getLogger(__name__)

DECISION_ID = "garage_open"
SCORE_FN_VERSION = "arrival_nb_v1"

SIGNAL_SCHEMA: dict[str, dict[str, Any]] = {
    "phone_gps": {"states": ("unknown", "far", "ring", "approach", "near", "home"),
                  "group": "phone_gps"},
    "in_car": {"states": ("unknown", "off", "on"), "group": "in_car"},
    "house_ble": {"states": ("unknown", "away", "home"), "group": "house_ble"},
    "camera_vehicle": {"states": ("unknown", "off", "on"), "group": "camera_vehicle"},
}
# The "present" states of each signal (the minimum-signal rule reads these).
PRESENT_STATES: dict[str, frozenset[str]] = {
    "phone_gps": frozenset({"approach", "near", "home"}),
    "in_car": frozenset({"on"}),
    "house_ble": frozenset({"home"}),
    "camera_vehicle": frozenset({"on"}),
}
_GPS_RANK = {"unknown": 0, "far": 1, "ring": 2, "approach": 3, "near": 4, "home": 5}
_GROUPS = {k: v["group"] for k, v in SIGNAL_SCHEMA.items()}


# ------------------------------------------------------------------ pure


def score(signals: dict[str, Any], lr_table: dict[str, Any] | None) -> float:
    """``score_fn``: naive Bayes over the groups, one contribution each."""
    return naive_bayes_score(signals, lr_table, _GROUPS)


def gate(signals: dict[str, Any], required: tuple[str, ...] | list[str]) -> bool:
    """``gate_fn``: every required signal shows a present state. Empty =
    score only. An unknown signal name never passes (fail closed)."""
    for name in required or ():
        if (signals or {}).get(name) not in PRESENT_STATES.get(name, frozenset()):
            return False
    return True


def gate_version(required: tuple[str, ...] | list[str]) -> str:
    return "gate:" + ",".join(sorted(required or ()))


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def phone_gps_state(
    distance_m: float | None, closing_kmh: float | None, tracker_home: bool, *,
    radius_m: float, near_m: float = AUTO_OPEN_NEAR_M,
    min_speed_kmh: float = AUTO_OPEN_MIN_SPEED_KMH,
) -> str:
    if tracker_home:
        return "home"
    if distance_m is None:
        return "unknown"
    if distance_m <= near_m:
        return "near"
    if distance_m > radius_m:
        return "far"
    if closing_kmh is not None and closing_kmh >= min_speed_kmh:
        return "approach"
    return "ring"


def in_car_state(raw_states: list[Any]) -> str:
    seen = False
    for raw in raw_states:
        if raw is None:
            continue
        val = str(raw).strip().lower()
        if val in ("unknown", "unavailable", ""):
            continue
        seen = True
        if val in GARAGE_IN_CAR_ON_STATES:
            return "on"
    return "off" if seen else "unknown"


def ble_state(raw_states: list[Any]) -> str:
    seen = False
    for raw in raw_states:
        if raw in (None, "unknown", "unavailable"):
            continue
        seen = True
        if raw == "home":
            return "home"
    return "away" if seen else "unknown"


def vehicle_state(legs: list[tuple[str, datetime | None]], now: datetime,
                  recent_s: float = AUTO_OPEN_VEHICLE_RECENT_S) -> str:
    """legs = [(state, last_changed)]."""
    if not legs:
        return "unknown"
    seen = False
    for state, lc in legs:
        if state in (None, "unknown", "unavailable"):
            continue
        seen = True
        if state == "on":
            return "on"
        if isinstance(lc, datetime) and (now - lc).total_seconds() < recent_s:
            return "on"
    return "off" if seen else "unknown"


# --------------------------------------------------------------- producer


class _Ring:
    __slots__ = ("id", "opened_at", "home_at")

    def __init__(self, now: datetime) -> None:
        self.id = uuid.uuid4().hex
        self.opened_at = now
        self.home_at: datetime | None = None


class ArrivalApproachProducer:
    """Stateful D3 wiring (registry-resolved inputs, approach rings,
    calibrator evaluations, consumer notifications)."""

    def __init__(
        self,
        hass: Any,
        *,
        now: Callable[[], datetime] | None = None,
        track_state: Callable[..., Any] | None = None,
        track_interval: Callable[..., Any] | None = None,
        entity_registry: Callable[[], Any] | None = None,
        vehicle_legs: Callable[[str], list[str]] | None = None,
        home_location: Callable[[], tuple[float, float] | None] | None = None,
    ) -> None:
        from homeassistant.util import dt as dt_util  # noqa: PLC0415

        self._hass = hass
        self._now = now or dt_util.utcnow
        if track_state is None:
            from homeassistant.helpers.event import (  # noqa: PLC0415
                async_track_state_change_event as track_state,
            )
        if track_interval is None:
            from homeassistant.helpers.event import (  # noqa: PLC0415
                async_track_time_interval as track_interval,
            )
        self._track_state = track_state
        self._track_interval = track_interval
        self._er_fn = entity_registry or self._default_er
        self._vehicle_legs_fn = vehicle_legs or self._default_vehicle_legs
        self._home_fn = home_location or self._default_home
        self._unsub_state: Any = None
        self._unsub_interval: Any = None
        self._tracked: set[str] = set()
        self._rings: dict[str, _Ring] = {}
        self._last_dist: dict[str, tuple[float, datetime]] = {}
        self._closing: dict[str, float | None] = {}
        self._latest: dict[tuple[str, str], dict[str, Any]] = {}
        self._resolved: dict[str, dict[str, list[str]]] = {}
        self.evaluations_total = 0
        self.last_eval_at: datetime | None = None
        self._torn_down = False

    # --------------------------------------------------------- defaults

    def _default_er(self) -> Any:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

        return er.async_get(self._hass)

    def _default_home(self) -> tuple[float, float] | None:
        cfg = getattr(self._hass, "config", None)
        lat, lon = getattr(cfg, "latitude", None), getattr(cfg, "longitude", None)
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            return float(lat), float(lon)
        return None

    def _default_vehicle_legs(self, door: str) -> list[str]:
        manager = (self._hass.data.get(DOMAIN) or {}).get("coordinator_manager")
        sc = getattr(manager, "coordinators", {}).get("security") if manager else None
        ctrl = getattr(sc, "garage_auto", None) if sc is not None else None
        if ctrl is None:
            return []
        try:
            return list(ctrl.door_inputs(door).vehicle)
        except Exception:  # noqa: BLE001
            return []

    # ------------------------------------------------------------ config

    def _cfg(self) -> dict[str, Any]:
        try:
            for entry in self._hass.config_entries.async_entries(DOMAIN):
                if (entry.data or {}).get(CONF_ENTRY_TYPE) == ENTRY_TYPE_COORDINATOR_MANAGER:
                    return {**(entry.data or {}), **(entry.options or {})}
        except Exception:  # noqa: BLE001
            pass
        return {}

    def persons(self) -> list[str]:
        raw = self._cfg().get(CONF_SECURITY_AUTO_OPEN_PERSONS) or []
        if isinstance(raw, str):
            raw = [raw]
        return [p for p in raw if isinstance(p, str) and p.startswith("person.")]

    def doors(self) -> list[str]:
        raw = self._cfg().get(CONF_SECURITY_GARAGE_ENTITIES) or []
        if isinstance(raw, str):
            raw = [raw]
        return [d for d in raw if isinstance(d, str) and d]

    def _radius(self) -> float:
        try:
            v = float(self._cfg().get(CONF_AUTO_OPEN_APPROACH_RADIUS_M,
                                      AUTO_OPEN_APPROACH_RADIUS_M))
        except (TypeError, ValueError):
            return float(AUTO_OPEN_APPROACH_RADIUS_M)
        return v if v > 0 else float(AUTO_OPEN_APPROACH_RADIUS_M)

    def resolve(self, person: str) -> dict[str, list[str]]:
        """Registry resolution of the person's evidence entities."""
        st = self._hass.states.get(person)
        trackers = list(((getattr(st, "attributes", None) or {}).get("device_trackers")) or [])
        reg = self._er_fn()
        gps: list[str] = []
        ble: list[str] = []
        devices: set[str] = set()
        for tid in trackers:
            try:
                ent = reg.async_get(tid)
            except Exception:  # noqa: BLE001
                ent = None
            platform = getattr(ent, "platform", None)
            did = getattr(ent, "device_id", None)
            if platform in GARAGE_BLE_TRACKER_PLATFORMS:
                ble.append(tid)
                continue
            if platform in GARAGE_GPS_SKIPPED_PLATFORMS or platform is None:
                continue
            tst = self._hass.states.get(tid)
            if (getattr(tst, "attributes", None) or {}).get("source_type") == "gps":
                gps.append(tid)
                if did:
                    devices.add(did)
        in_car: list[str] = []
        raw = self._cfg().get(CONF_PERSON_IN_CAR_ENTITIES) or []
        if isinstance(raw, dict):
            mapped = raw.get(person) or []
            in_car = [e for e in mapped if isinstance(e, str)]
        else:
            for eid in (raw if isinstance(raw, list) else [raw]):
                if not isinstance(eid, str):
                    continue
                try:
                    ent = reg.async_get(eid)
                except Exception:  # noqa: BLE001
                    ent = None
                if getattr(ent, "device_id", None) in devices:
                    in_car.append(eid)
        out = {"gps": gps, "ble": ble, "in_car": in_car}
        self._resolved[person] = out
        return out

    # --------------------------------------------------------- lifecycle

    async def async_setup(self) -> None:
        self._resubscribe()
        self._unsub_interval = self._track_interval(
            self._hass, self._on_interval, timedelta(seconds=GARAGE_INPUT_RESOLVE_TTL_S)
        )

    async def async_teardown(self) -> None:
        self._torn_down = True
        for unsub in (self._unsub_state, self._unsub_interval):
            if unsub is not None:
                try:
                    unsub()
                except Exception:  # noqa: BLE001
                    pass
        self._unsub_state = None
        self._unsub_interval = None

    def _resubscribe(self) -> None:
        ents: set[str] = set()
        persons = self.persons()
        for p in persons:
            ents.add(p)
            r = self.resolve(p)
            for k in ("gps", "ble", "in_car"):
                ents.update(r[k])
        for door in self.doors():
            ents.update(self._vehicle_legs_fn(door))
        if ents == self._tracked and self._unsub_state is not None:
            return
        if self._unsub_state is not None:
            try:
                self._unsub_state()
            except Exception:  # noqa: BLE001
                pass
            self._unsub_state = None
        self._tracked = ents
        if ents:
            self._unsub_state = self._track_state(self._hass, sorted(ents), self._on_state)

    @callback
    def _on_interval(self, _now: Any = None) -> None:
        if self._torn_down:
            return
        self._resubscribe()
        for p in self.persons():
            self.update(p)

    @callback
    def _on_state(self, event: Any) -> None:
        if self._torn_down:
            return
        eid = (getattr(event, "data", {}) or {}).get("entity_id")
        for p in self.persons():
            r = self._resolved.get(p) or self.resolve(p)
            if eid == p or eid in r["gps"] or eid in r["ble"] or eid in r["in_car"]:
                self.update(p)
            elif eid in self._tracked and eid not in {p}:
                # a vehicle leg: every person in a ring re-evaluates
                if p in self._rings:
                    self.update(p)

    # ------------------------------------------------------------ signals

    def _distance(self, person: str, gps: list[str]) -> tuple[float | None, bool]:
        home = self._home_fn()
        best: float | None = None
        tracker_home = False
        for tid in gps:
            st = self._hass.states.get(tid)
            if st is None:
                continue
            if st.state == "home":
                tracker_home = True
            attrs = getattr(st, "attributes", None) or {}
            lat, lon = attrs.get("latitude"), attrs.get("longitude")
            if home is None or not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
                continue
            d = haversine_m(float(lat), float(lon), home[0], home[1])
            best = d if best is None else min(best, d)
        return best, tracker_home

    def signals(self, person: str, door: str, now: datetime) -> dict[str, str]:
        r = self._resolved.get(person) or self.resolve(person)
        dist, tracker_home = self._distance(person, r["gps"])
        if dist is not None:
            prev = self._last_dist.get(person)
            if prev is not None and prev[0] != dist:
                dt_s = (now - prev[1]).total_seconds()
                if dt_s > 0:
                    self._closing[person] = (prev[0] - dist) / dt_s * 3.6
            if prev is None or prev[0] != dist:
                self._last_dist[person] = (dist, now)
        closing = self._closing.get(person)
        last = self._last_dist.get(person)
        if last is None or (now - last[1]).total_seconds() > AUTO_OPEN_CLOSING_SPEED_MAX_AGE_S:
            closing = None  # A-M2: a stale speed never holds `approach`
        gps_state = phone_gps_state(
            dist, closing, tracker_home, radius_m=self._radius()
        )
        car = in_car_state([getattr(self._hass.states.get(e), "state", None)
                            for e in r["in_car"]])
        if not r["in_car"]:
            car = "unknown"
        ble = ble_state([getattr(self._hass.states.get(e), "state", None)
                         for e in r["ble"]])
        legs = []
        for leg in self._vehicle_legs_fn(door):
            st = self._hass.states.get(leg)
            legs.append((getattr(st, "state", None), getattr(st, "last_changed", None)))
        return {
            "phone_gps": gps_state, "in_car": car, "house_ble": ble,
            "camera_vehicle": vehicle_state(legs, now),
        }

    # ---------------------------------------------------------------- ring

    def _away_long_enough(self, pst: Any, now: datetime) -> bool:
        if pst is None or pst.state in ("home", "unknown", "unavailable"):
            return False
        lc = getattr(pst, "last_changed", None)
        if not isinstance(lc, datetime):
            return False
        return (now - lc).total_seconds() >= AUTO_OPEN_MIN_AWAY_MIN * 60

    def _end_ring(self, person: str, now: datetime) -> None:
        ring = self._rings.pop(person, None)
        if ring is None:
            return
        cal = (self._hass.data.get(DOMAIN) or {}).get("decision_calibrator")
        for door in self.doors():
            self._latest.pop((person, door), None)
            if cal is not None:
                try:
                    cal.end_episode(DECISION_ID, person, door, now)
                except Exception:  # noqa: BLE001
                    pass

    def update(self, person: str) -> None:
        """Recompute the person's ring + per-door confidence; evaluate."""
        if self._torn_down or person not in self.persons():
            return
        now = self._now()
        pst = self._hass.states.get(person)
        ring = self._rings.get(person)
        if ring is not None:
            if ring.home_at is None and getattr(pst, "state", None) == "home":
                ring.home_at = now
            if (
                (ring.home_at and (now - ring.home_at).total_seconds() > AUTO_OPEN_EPISODE_CLOSE_S)
                or (now - ring.opened_at).total_seconds() > AUTO_OPEN_EPISODE_MAX_S
            ):
                self._end_ring(person, now)
                return
        doors = self.doors()
        if not doors:
            return
        sig0 = self.signals(person, doors[0], now)
        if ring is None:
            if not self._away_long_enough(pst, now):
                return
            if sig0["phone_gps"] not in ("ring", "approach", "near", "home") and (
                sig0["house_ble"] != "home"
            ):
                return
            ring = _Ring(now)
            self._rings[person] = ring
        elif sig0["phone_gps"] == "far" and ring.home_at is None and sig0["house_ble"] != "home":
            self._end_ring(person, now)  # turned away
            return
        cal = (self._hass.data.get(DOMAIN) or {}).get("decision_calibrator")
        res = None
        if cal is not None:
            try:
                res = cal.result(DECISION_ID)
            except Exception:  # noqa: BLE001
                res = None
        lr_table = getattr(res, "lr_table", None) or {}
        table_version = getattr(res, "table_version", None)
        for door in doors:
            sig = sig0 if door == doors[0] else self.signals(person, door, now)
            conf = score(sig, lr_table)
            fired = sorted(k for k, v in sig.items() if v in PRESENT_STATES[k])
            self._latest[(person, door)] = {
                "score": conf, "episode_hint": ring.id, "groups_fired": fired,
                "table_version": table_version, "signals": dict(sig), "at": now,
            }
            self.evaluations_total += 1
            self.last_eval_at = now
            if cal is not None:
                try:
                    cal.evaluate(DECISION_ID, person, door, now, sig,
                                 table_version=table_version, episode_hint=ring.id)
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("Arrival approach: evaluate failed", exc_info=True)
            for listener in list((self._hass.data.get(DOMAIN) or {}).get(
                "arrival_confidence_listeners", []
            )):
                try:
                    listener(person, door)
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("Arrival approach: listener raised", exc_info=True)

    # ------------------------------------------------------------- read API

    def get_arrival_confidence(self, person: str, door: str) -> tuple | None:
        """``(score, episode_hint, groups_fired, table_version)`` or None."""
        rec = self._latest.get((person, door))
        if rec is None:
            return None
        return (rec["score"], rec["episode_hint"], list(rec["groups_fired"]),
                rec["table_version"])

    def latest(self, person: str, door: str) -> dict[str, Any] | None:
        rec = self._latest.get((person, door))
        return dict(rec) if rec else None

    def snapshot(self) -> dict[str, Any]:
        return {
            "arrival_rings": {p: r.id for p, r in self._rings.items()},
            "arrival_confidence": {
                f"{p}|{d}": round(v["score"], 3) for (p, d), v in self._latest.items()
            },
            "arrival_evaluations_total": self.evaluations_total,
            "arrival_in_car_entities": {p: r["in_car"] for p, r in self._resolved.items()},
        }
