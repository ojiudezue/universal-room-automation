"""GARAGE-ARRIVE-DEPART-AUTO-1 D3: per-person arrival-confidence producer.

Plan: ``docs/planning/PLANNING_garage_arrive_depart.md`` rev 2 §5 D3, §4.2;
garage arc completion ``PLANNING_garage_arc_completion.md`` rev 2 B1c, B2a,
B2d, B2e (INV-C1, INV-C4, INV-C5).

Identity model: this module PRODUCES an F5-class graded fact ("P's car is
arriving at door D", a probability) and CONSUMES F1 (``person.*`` state,
the person's own device_trackers). It acts on nothing: it does not emit
``SIGNAL_PERSON_ARRIVING`` (whose consumers are the lockout P2 and HVAC), it
calls no service. Its one access consumer is Security's AutoOpenController
(D4), where the policy (allowlist, binding, threshold, minimum signal,
gates) lives. The calibrator records every evaluation (seam C3).

Who is scored (B2e, INV-C4): EVERY resident (``security_lock_regime
.is_resident``: a ``person.*`` not in the lockout excluded-persons list)
with at least one GPS tracker, against every configured door. The allowlist
and the per-person door binding are the CONSUMER's gates, never the
producer's (enforcing them here would starve training of episodes).

Evidence groups (INV-G5: at most ONE contribution per group per episode):

* ``phone_gps`` - the person's GPS device_trackers: the HA ``person.*``
  trackers PLUS the profile ``phone_trackers`` (linked inside URA, registry
  platform ``icloud3`` / ``mobile_app``; an iCloud3 tracker is never added to
  the HA person, which would move HA's own home/away for every coordinator).
  ``GARAGE_GPS_SKIPPED_PLATFORMS`` is empty since the completion cycle
  (iCloud3 counts, T1); an iCloud3 tracker that mirrors an app tracker in the
  set (``mobile_app`` attribute) is dropped as the same evidence source. The
  strongest state across the person's GPS trackers
  is the ONE value, so a second tracker can never add a second
  contribution. Distance is computed from each fix to the HA home location;
  the approach state comes from the CLOSING speed between successive fixes
  of the SAME tracker (one speed series per tracker, B2a: mixing an app fix
  and an iCloud3 fix would read as a 180 km/h approach).
* ``in_car`` - the person's profile ``in_car_entities`` if set, else
  ``CONF_PERSON_IN_CAR_ENTITIES`` assigned by registry device (the entity's
  device is one of the person's tracker devices) or an explicit
  ``{person: [entities]}`` mapping. An Android Bluetooth-connection sensor
  (state = a count, ``GARAGE_BT_CONNECTED_ATTR`` = the connected names) reads
  ``on`` only when one of the profile's ``car_bluetooth`` names is connected.
* ``house_ble`` - the person's device_trackers on a BLE platform
  (``GARAGE_BLE_TRACKER_PLATFORMS``), resolved by registry ``platform``. Never
  required by any default gate or blocker (INV-C5).
* ``exterior_vehicle`` - the door's APPROACH-camera vehicle legs
  (``GarageAutoController.door_inputs(door).exterior_vehicle``: perimeter
  cameras only, never a room's camera or a garage-area camera, INV-C1). No
  identity: corroborates. Interior garage-vehicle sources never reach the
  score; they serve close safety (edge-only) and the entry label.

Pure helpers at the top; ``ArrivalApproachProducer`` is the stateful wiring.
"""

from __future__ import annotations

import logging
import math
import uuid
from datetime import datetime, timedelta
from typing import Any, Callable

from homeassistant.core import callback
from homeassistant.helpers.event import (
    async_track_state_change_event as _ha_track_state,
    async_track_time_interval as _ha_track_interval,
)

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
    CONF_SECURITY_GARAGE_ENTITIES,
    DOMAIN,
    ENTRY_TYPE_COORDINATOR_MANAGER,
    GARAGE_BLE_TRACKER_PLATFORMS,
    GARAGE_BT_CONNECTED_ATTR,
    GARAGE_GPS_SKIPPED_PLATFORMS,
    GARAGE_ICLOUD3_MIRROR_ATTR,
    GARAGE_IN_CAR_ON_STATES,
    GARAGE_INPUT_RESOLVE_TTL_S,
    GARAGE_PROFILE_TRACKER_PLATFORMS,
)
from .domain_coordinators.decision_calibration import naive_bayes_score

_LOGGER = logging.getLogger(__name__)

DECISION_ID = "garage_open"
# B1c: `camera_vehicle` -> `exterior_vehicle` changes the signal schema, so
# the ledger hash changes and the calibrator resets the (empty) ledger once.
SCORE_FN_VERSION = "arrival_nb_v2"

SIGNAL_SCHEMA: dict[str, dict[str, Any]] = {
    "phone_gps": {"states": ("unknown", "far", "ring", "approach", "near", "home"),
                  "group": "phone_gps"},
    "in_car": {"states": ("unknown", "off", "on"), "group": "in_car"},
    "house_ble": {"states": ("unknown", "away", "home"), "group": "house_ble"},
    "exterior_vehicle": {"states": ("unknown", "off", "on"), "group": "exterior_vehicle"},
}
# The "present" states of each signal (the minimum-signal rule reads these).
PRESENT_STATES: dict[str, frozenset[str]] = {
    "phone_gps": frozenset({"approach", "near", "home"}),
    "in_car": frozenset({"on"}),
    "house_ble": frozenset({"home"}),
    "exterior_vehicle": frozenset({"on"}),
}
_GPS_RANK = {"unknown": 0, "far": 1, "ring": 2, "approach": 3, "near": 4, "home": 5}
_GROUPS = {k: v["group"] for k, v in SIGNAL_SCHEMA.items()}


# ------------------------------------------------------------------ pure


def score(signals: dict[str, Any], lr_table: dict[str, Any] | None) -> float:
    """``score_fn``: naive Bayes over the groups, one contribution each."""
    return naive_bayes_score(signals, lr_table, _GROUPS)


def gate(signals: dict[str, Any], required: tuple[str, ...] | list[str]) -> bool:
    """``gate_fn``: every required signal shows a present state. Empty =
    score only. An unknown signal name never passes (fail closed; a stored
    legacy ``camera_vehicle`` requirement keeps failing until re-saved)."""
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


def best_gps_state(states: list[str]) -> str:
    """INV-G5: the ONE phone_gps value = the strongest state across the
    person's trackers (``home`` > ``near`` > ``approach`` > ``ring`` >
    ``far`` > ``unknown``)."""
    best = "unknown"
    for s in states:
        if _GPS_RANK.get(s, 0) > _GPS_RANK[best]:
            best = s
    return best


def bt_connected_names(attributes: dict[str, Any] | None) -> list[str] | None:
    """The connected-device names of an Android Bluetooth-connection sensor
    (``GARAGE_BT_CONNECTED_ATTR``: a list of ``"MAC (name)"`` strings, B0 #3),
    lower-cased; None when the entity carries no such attribute."""
    raw = (attributes or {}).get(GARAGE_BT_CONNECTED_ATTR)
    if raw is None:
        return None
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple, set)):
        return None
    return [str(x).strip().lower() for x in raw if str(x).strip()]


def in_car_state_of(state_obj: Any, car_bluetooth: list[str] | None = None) -> str | None:
    """One in-car entity's reading: ``"on"`` / ``"off"`` / None (no reading).

    A Bluetooth-connection sensor (B2d, T7) is read through its connected
    names: ``on`` when one of the person's ``car_bluetooth`` names /
    addresses is a substring of a connected entry, else ``off`` (earbuds are
    not a car; an empty car list never reads in-car; the count state is
    never read as a boolean). Any other entity reads through its state and
    ``GARAGE_IN_CAR_ON_STATES``.
    """
    if state_obj is None:
        return None
    names = bt_connected_names(getattr(state_obj, "attributes", None))
    if names is not None:
        wanted = [str(n).strip().lower() for n in (car_bluetooth or []) if str(n).strip()]
        if not wanted:
            return "off"
        return "on" if any(w in n for n in names for w in wanted) else "off"
    raw = getattr(state_obj, "state", None)
    if raw is None:
        return None
    val = str(raw).strip().lower()
    if val in ("unknown", "unavailable", ""):
        return None
    return "on" if val in GARAGE_IN_CAR_ON_STATES else "off"


def in_car_state(raw_states: list[Any]) -> str:
    """Group value over plain state strings (``on`` wins; all unreadable =
    ``unknown``). Entity objects go through :func:`in_car_state_of`."""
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
        self._track_state = track_state or _ha_track_state
        self._track_interval = track_interval or _ha_track_interval
        self._er_fn = entity_registry or self._default_er
        self._vehicle_legs_fn = vehicle_legs or self._default_vehicle_legs
        self._home_fn = home_location or self._default_home
        self._unsub_state: Any = None
        self._unsub_interval: Any = None
        self._tracked: set[str] = set()
        self._rings: dict[str, _Ring] = {}
        # B2a: one closing-speed series PER TRACKER, keyed (person, tracker).
        self._last_dist: dict[tuple[str, str], tuple[float, datetime]] = {}
        self._closing: dict[tuple[str, str], float | None] = {}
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
        """INV-C1: ONLY the door's exterior (approach-camera) vehicle legs."""
        manager = (self._hass.data.get(DOMAIN) or {}).get("coordinator_manager")
        sc = getattr(manager, "coordinators", {}).get("security") if manager else None
        ctrl = getattr(sc, "garage_auto", None) if sc is not None else None
        if ctrl is None:
            return []
        try:
            return list(ctrl.door_inputs(door).exterior_vehicle)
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

    def _profile(self, person: str) -> dict[str, Any]:
        from .person_profiles import get_person_profile  # noqa: PLC0415

        try:
            return dict(get_person_profile(self._cfg(), person) or {})
        except Exception:  # noqa: BLE001
            return {}

    def persons(self) -> list[str]:
        """B2e (INV-C4): every RESIDENT with >= 1 GPS tracker, in entity-id
        order. Not the allowlist: that is the consumer's gate."""
        from .domain_coordinators.security_lock_regime import is_resident  # noqa: PLC0415

        cfg = self._cfg()
        out: list[str] = []
        try:
            states = list(self._hass.states.async_all("person"))
        except Exception:  # noqa: BLE001
            states = []
        for st in states:
            pid = getattr(st, "entity_id", None)
            if not is_resident(pid, cfg):
                continue
            r = self._resolved.get(pid) or self.resolve(pid)
            if r["gps"]:
                out.append(pid)
        return sorted(out)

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
        from .person_profiles import (  # noqa: PLC0415
            car_bluetooth, in_car_entities, phone_trackers,
        )

        st = self._hass.states.get(person)
        trackers = list(((getattr(st, "attributes", None) or {}).get("device_trackers")) or [])
        profile = self._profile(person)
        reg = self._er_fn()
        # B2a (orchestrator constraint): profile phone trackers are linked
        # INSIDE URA, never added to the HA person; only a registry platform
        # in GARAGE_PROFILE_TRACKER_PLATFORMS counts (no name guessing).
        for tid in phone_trackers(profile):
            if tid in trackers:
                continue
            try:
                ent = reg.async_get(tid)
            except Exception:  # noqa: BLE001
                ent = None
            if getattr(ent, "platform", None) in GARAGE_PROFILE_TRACKER_PLATFORMS:
                trackers.append(tid)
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
        # Dedupe (B0 §0 finding 2): an iCloud3 tracker whose mirror attribute
        # names an app tracker already in the set is the SAME evidence source.
        mirrored: list[str] = []
        for tid in gps:
            tst = self._hass.states.get(tid)
            mirror = (getattr(tst, "attributes", None) or {}).get(GARAGE_ICLOUD3_MIRROR_ATTR)
            if isinstance(mirror, str) and mirror in gps and mirror != tid:
                mirrored.append(tid)
        gps = [t for t in gps if t not in mirrored]
        in_car: list[str] = list(in_car_entities(profile))  # B2d: profile first
        if not in_car:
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
        out = {"gps": gps, "ble": ble, "in_car": in_car,
               "car_bt": list(car_bluetooth(profile))}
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
        self._resolved.clear()  # re-resolve every resident this interval
        persons = self.persons()
        for p in persons:
            ents.add(p)
            r = self._resolved.get(p) or self.resolve(p)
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

    def _tracker_fix(self, tid: str) -> tuple[float | None, bool, datetime | None]:
        """(distance to home, tracker reads home, fix stamp) for ONE tracker."""
        st = self._hass.states.get(tid)
        if st is None:
            return None, False, None
        home = self._home_fn()
        attrs = getattr(st, "attributes", None) or {}
        lat, lon = attrs.get("latitude"), attrs.get("longitude")
        dist = None
        if home is not None and isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            dist = haversine_m(float(lat), float(lon), home[0], home[1])
        stamp = getattr(st, "last_updated", None)
        return dist, st.state == "home", stamp if isinstance(stamp, datetime) else None

    def _tracker_gps_state(self, person: str, tid: str, now: datetime) -> str:
        """B2a: the tracker's own closing-speed series (its own fixes and
        stamps), so two trackers of one person never mix into a spurious
        approach speed."""
        dist, is_home, stamp = self._tracker_fix(tid)
        key = (person, tid)
        if dist is not None:
            at = stamp or now
            prev = self._last_dist.get(key)
            if prev is not None and prev[0] != dist:
                dt_s = (at - prev[1]).total_seconds()
                if dt_s > 0:
                    self._closing[key] = (prev[0] - dist) / dt_s * 3.6
            if prev is None or prev[0] != dist:
                self._last_dist[key] = (dist, at)
        closing = self._closing.get(key)
        last = self._last_dist.get(key)
        if last is None or (now - last[1]).total_seconds() > AUTO_OPEN_CLOSING_SPEED_MAX_AGE_S:
            closing = None  # A-M2: a stale speed never holds `approach`
        return phone_gps_state(dist, closing, is_home, radius_m=self._radius())

    def signals(self, person: str, door: str, now: datetime) -> dict[str, str]:
        r = self._resolved.get(person) or self.resolve(person)
        gps_state = best_gps_state(
            [self._tracker_gps_state(person, tid, now) for tid in r["gps"]]
        )
        car = "unknown"
        if r["in_car"]:
            readings = [in_car_state_of(self._hass.states.get(e), r.get("car_bt"))
                        for e in r["in_car"]]
            seen = [x for x in readings if x is not None]
            if seen:
                car = "on" if "on" in seen else "off"
        ble = ble_state([getattr(self._hass.states.get(e), "state", None)
                         for e in r["ble"]])
        legs = []
        for leg in self._vehicle_legs_fn(door):
            st = self._hass.states.get(leg)
            legs.append((getattr(st, "state", None), getattr(st, "last_changed", None)))
        return {
            "phone_gps": gps_state, "in_car": car, "house_ble": ble,
            "exterior_vehicle": vehicle_state(legs, now),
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
            "arrival_scored_persons": self.persons(),
            "arrival_in_car_entities": {p: r["in_car"] for p, r in self._resolved.items()},
            "arrival_exterior_vehicle_sources": {
                d: list(self._vehicle_legs_fn(d)) for d in self.doors()
            },
        }
