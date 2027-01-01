"""ICLOUD3-STATZONE-PRESENCE-AUDIT-1 D4 + D4b
(PLANNING_face_trust_home_rule_and_zone_edges.md §2.3 / §3.3 / §3.4).

D4: a named zone (iCloud3 ``StatZon2``, ``work``) is AWAY at every person.*
edge reader: ``home -> zone`` is a departure, ``zone -> home`` an arrival;
``unknown`` / ``unavailable`` are never a reading.
D4b: the security ``not_home -> zone`` "approaching" expected arrival (a
person-agnostic alarm sanction) is added only when the person's own GPS fix
on that edge is within SECURITY_APPROACH_ZONE_MAX_KM of the HA home.

Every test drives the REAL enclosing method (GarageAutoController person
listener + confirm, SecurityCoordinator._handle_person_state_change and its
SanctionChecker, PresenceCoordinator._handle_geofence_change,
ResidencyTracker.on_event). Oracles are hand literals (distances computed by
hand from the coordinates below), never the imported constants. No source
greps.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from _lockout_harness import TZ, World, load  # noqa: F401

import test_garage_auto_d1_d2 as G
from test_residency_wiring import _coord as _presence_coord

from custom_components.universal_room_automation.domain_coordinators.residency import (
    KIND_ARRIVAL,
    KIND_DEPARTURE,
    ResidencyTracker,
)

AE = G.AE
const = load("const")
sec = load("domain_coordinators.security")

ZONE = "StatZon2"
HOME_LAT, HOME_LON = 30.0, -97.0
# 0.0135 deg latitude ~= 1.50 km (1 deg lat ~= 110.9 km at 30 N): inside 2 km.
NEAR = {"latitude": 30.0135, "longitude": -97.0}
# 0.027 deg latitude ~= 3.0 km: outside 2 km (the default), inside 5 km.
MID = {"latitude": 30.027, "longitude": -97.0}
# Lagos, Nigeria: ~10,700 km from central Texas.
LAGOS = {"latitude": 6.5244, "longitude": 3.3792}


# ----------------------------------------------------------- pure helpers


def test_is_away_reading_table():
    """Hand table: not_home and any named zone are away; home / unknown /
    unavailable / None / "" / non-str never are. Edges follow."""
    table = {
        "not_home": True, ZONE: True, "work": True, "Lagos": True,
        "home": False, "unknown": False, "unavailable": False, None: False,
        "": False, 3: False,
    }
    for value, want in table.items():
        assert AE.is_away_reading(value) is want, value
    assert AE.is_departure_edge("home", ZONE) is True
    assert AE.is_departure_edge("home", "not_home") is True
    assert AE.is_departure_edge("home", "unknown") is False
    assert AE.is_departure_edge(ZONE, "not_home") is False
    assert AE.is_arrival_edge(ZONE, "home") is True
    assert AE.is_arrival_edge("not_home", "home") is True
    assert AE.is_arrival_edge("unknown", "home") is False
    assert AE.is_arrival_edge("unavailable", "home") is False
    assert AE.is_arrival_edge(None, "home") is False


class _S:
    def __init__(self, state, attrs=None, lc=None):
        self.state = state
        self.attributes = dict(attrs or {})
        self.last_changed = lc


def test_stale_source_departure_zone():
    """The departure stale-source judge treats a zone like not_home: a zone
    reading with a fresh source is NOT stale, with an old source IS stale
    (before the fix a zone was never judged: always False)."""
    src = "device_tracker.phone"
    fresh = {src: _S(ZONE, lc=G.T0)}
    p_fresh = _S(ZONE, {"source": src}, G.T0)
    p_stale = _S(ZONE, {"source": src}, G.T0.replace(hour=G.T0.hour + 1))
    assert AE.stale_source_departure(fresh.get, G.P, 10.0, person_state=p_fresh) is False
    assert AE.stale_source_departure(fresh.get, G.P, 10.0, person_state=p_stale) is True
    assert AE.stale_source_departure(
        fresh.get, G.P, 10.0, person_state=_S("unknown", {"source": src}, G.T0)) is False


# ----------------------------------------------------------- garage (D2 hold)


def _depart_to(r, state):
    """A real departure to ``state``: the source tracker moves with it."""
    r.w.set_state("device_tracker.resident_phone", state)
    r.w.set_state(G.P, state, {"source": "device_tracker.resident_phone"})


@pytest.mark.asyncio
async def test_garage_hold_on_zone_departure():
    """home -> StatZon2 starts the departure hold and closes the bound door
    60 s after the edge (before the fix: no hold, no close)."""
    r = await G.make()
    G.open_door(r)
    await G.at(r, 30)
    _depart_to(r, ZONE)
    assert G.P in r.ctrl._depart_hold
    await r.w.advance(59)
    await G.settle()
    assert G.closes(r.w) == []
    await r.w.advance(1)
    await G.settle()
    assert G.closes(r.w) == [G.DOOR_A]
    assert r.ctrl.last_decision["reason"] == "departure"


@pytest.mark.asyncio
async def test_garage_hold_survives_not_home_to_zone():
    """not_home -> StatZon1 inside the 10 s hold keeps it (the person is
    still away); the door closes as for a plain departure."""
    r = await G.make()
    G.open_door(r)
    await G.at(r, 30)
    _depart_to(r, "not_home")
    await r.w.advance(3)
    _depart_to(r, "StatZon1")
    assert G.P in r.ctrl._depart_hold
    await r.w.advance(60)
    await G.settle()
    assert G.closes(r.w) == [G.DOOR_A]


@pytest.mark.asyncio
async def test_garage_confirm_zone_state():
    """The confirm re-reads person.*: a person in a named zone at confirm
    time is still departed. Here the hold starts on home -> not_home and the
    person is in a zone when the 10 s hold fires, with the state carrying a
    fresh source. (Hold survival is covered above; this pins the confirm
    read: reverting it to `== not_home` drops the departure.)"""
    r = await G.make()
    G.open_door(r)
    await G.at(r, 30)
    _depart_to(r, "not_home")
    # Zone reading arrives inside the hold, the hold survives (D4); at the
    # confirm the state is the zone.
    await r.w.advance(1)
    _depart_to(r, ZONE)
    await r.w.advance(10)
    await G.settle()
    assert r.ctrl._depart_pending, "confirm must accept a zone reading"
    await r.w.advance(60)
    await G.settle()
    assert G.closes(r.w) == [G.DOOR_A]


@pytest.mark.asyncio
async def test_unknown_edges_ignored_garage_security():
    """home -> unknown starts no garage hold; unknown -> home adds no
    security expected arrival."""
    r = await G.make()
    G.open_door(r)
    await G.at(r, 30)
    r.w.set_state(G.P, "unknown")
    assert r.ctrl._depart_hold == {}
    await G.at(r, 300)
    assert G.closes(r.w) == []

    sc, checker = _sc()
    sc._handle_person_state_change(_ev("person.oji", "unknown", "home"))
    assert checker._expected_arrivals == {}



@pytest.mark.asyncio
async def test_garage_home_edge_only_on_real_arrival():
    """Review A-1: the garage auto-open home edge (note_home_edge: lead-watch
    arrival + door-pairing learning) fires on not_home -> home and
    StatZon2 -> home, never on unavailable -> home / unknown -> home (a
    tracker restore while the resident is home)."""
    r = await G.make()
    edges = []
    r.ctrl.auto_open = SimpleNamespace(
        note_home_edge=lambda pid, now: edges.append((pid, pid and now)))
    r.w.set_state(G.P, "unavailable")
    r.w.set_state(G.P, "home")
    r.w.set_state(G.P, "unknown")
    r.w.set_state(G.P, "home")
    assert edges == []
    r.w.set_state(G.P, "not_home")
    r.w.set_state(G.P, "home")
    assert [e[0] for e in edges] == [G.P]
    r.w.set_state(G.P, ZONE)
    r.w.set_state(G.P, "home")
    assert [e[0] for e in edges] == [G.P, G.P]
    r.ctrl.auto_open = None

# ----------------------------------------------------------- security (D4 / D4b)


def _sc(*, armed=True):
    w = World(G.T0, {}, entry_type=const.ENTRY_TYPE_COORDINATOR_MANAGER)
    w.hass.data[const.DOMAIN] = {}
    w.hass.config = SimpleNamespace(latitude=HOME_LAT, longitude=HOME_LON)
    sc = sec.SecurityCoordinator(w.hass, lock_entities=[], garage_entities=[])
    sc._armed_state = sec.ArmedState.ARMED_AWAY if armed else sec.ArmedState.DISARMED
    return sc, sc._sanction_checker


def _ev(eid, old, new, attrs=None):
    return SimpleNamespace(data={
        "entity_id": eid,
        "old_state": SimpleNamespace(state=old, attributes={}),
        "new_state": SimpleNamespace(state=new, attributes=dict(attrs or {})),
    })


def _window_min(checker, eid):
    """Minutes of the expected-arrival window registered for ``eid``."""
    from homeassistant.util import dt as dt_util

    exp = checker._expected_arrivals[eid]
    return round((exp - dt_util.utcnow()).total_seconds() / 60)


def test_security_expected_arrival_from_zone():
    """StatZon2 -> home is an arrival: a 10-min expected arrival (before the
    fix only not_home -> home counted)."""
    sc, checker = _sc()
    sc._handle_person_state_change(_ev("person.oji", ZONE, "home"))
    assert list(checker._expected_arrivals) == ["person.oji"]
    assert _window_min(checker, "person.oji") == 10


def test_statzone_abroad_no_expected_arrival():
    """not_home -> StatZon2 with the person's fix in Lagos (~10,700 km)
    adds nothing (before: a 30-min person-agnostic sanction)."""
    sc, checker = _sc()
    sc._handle_person_state_change(_ev("person.oji", "not_home", ZONE, LAGOS))
    assert checker._expected_arrivals == {}


def test_nearby_zone_adds_expected_arrival():
    """A fix ~1.5 km from home: the 30-min approach arrival is added (the
    branch still works for a zone near home). ~3 km: nothing at the 2 km
    default."""
    sc, checker = _sc()
    sc._handle_person_state_change(_ev("person.oji", "not_home", ZONE, NEAR))
    assert list(checker._expected_arrivals) == ["person.oji"]
    assert _window_min(checker, "person.oji") == 30
    sc2, checker2 = _sc()
    sc2._handle_person_state_change(_ev("person.oji", "not_home", ZONE, MID))
    assert checker2._expected_arrivals == {}


def test_approach_no_coordinates_skips():
    sc, checker = _sc()
    sc._handle_person_state_change(_ev("person.oji", "not_home", ZONE, {}))
    assert checker._expected_arrivals == {}
    sc._handle_person_state_change(
        _ev("person.oji", "not_home", ZONE, {"latitude": 30.0135}))
    assert checker._expected_arrivals == {}


def test_approach_radius_zero_off(monkeypatch):
    """Knob <= 0 turns the approach branch off even for a zone 1.5 km away;
    a radius of 5 km admits the ~3 km fix (the knob is read at call time)."""
    import sys

    knob_mod = sys.modules[sec.SecurityCoordinator.__module__]._ura_const
    monkeypatch.setattr(knob_mod, "SECURITY_APPROACH_ZONE_MAX_KM", 0)
    sc, checker = _sc()
    sc._handle_person_state_change(_ev("person.oji", "not_home", ZONE, NEAR))
    assert checker._expected_arrivals == {}
    # A fix exactly at the home point (0 km) still adds nothing at 0 km.
    sc._handle_person_state_change(_ev("person.oji", "not_home", ZONE,
                                       {"latitude": HOME_LAT, "longitude": HOME_LON}))
    assert checker._expected_arrivals == {}
    monkeypatch.setattr(knob_mod, "SECURITY_APPROACH_ZONE_MAX_KM", 5.0)
    sc._handle_person_state_change(_ev("person.oji", "not_home", ZONE, MID))
    assert list(checker._expected_arrivals) == ["person.oji"]


def test_approach_nan_distance_fails_closed(monkeypatch):
    """Review A-2: a non-finite distance adds no expected arrival. HA's
    distance() returns None for a NaN coordinate today, so the NaN is
    injected at the library seam to pin the gate itself; the real NaN
    fix is also refused."""
    sc, checker = _sc()
    sc._handle_person_state_change(
        _ev("person.oji", "not_home", ZONE, {"latitude": float("nan"),
                                             "longitude": -97.0}))
    assert checker._expected_arrivals == {}
    monkeypatch.setattr(sec._ha_location, "distance",
                        lambda *a, **k: float("nan"))
    sc._handle_person_state_change(_ev("person.oji", "not_home", ZONE, NEAR))
    assert checker._expected_arrivals == {}
    monkeypatch.setattr(sec._ha_location, "distance",
                        lambda *a, **k: float("inf"))
    sc._handle_person_state_change(_ev("person.oji", "not_home", ZONE, NEAR))
    assert checker._expected_arrivals == {}
    # Control: the same edge with a finite 1.5 km distance is sanctioned.
    monkeypatch.setattr(sec._ha_location, "distance", lambda *a, **k: 1500.0)
    sc._handle_person_state_change(_ev("person.oji", "not_home", ZONE, NEAR))
    assert list(checker._expected_arrivals) == ["person.oji"]


def test_armed_away_entry_alerts_after_statzone_entry():
    """The harm (review HIGH-3): armed_away, a Lagos zone edge, then a door
    entry with nobody home -> NOT sanctioned. The same entry after a nearby
    zone edge IS sanctioned (the discriminator)."""
    sc, checker = _sc()
    sc._handle_person_state_change(_ev("person.oji", "not_home", ZONE, LAGOS))
    verdict = checker.check_entry({"census": {"persons_home": []}})
    assert verdict != sec.EntryVerdict.SANCTIONED
    sc2, checker2 = _sc()
    sc2._handle_person_state_change(_ev("person.oji", "not_home", ZONE, NEAR))
    assert checker2.check_entry({"census": {"persons_home": []}}) == (
        sec.EntryVerdict.SANCTIONED)


# ----------------------------------------------------------- presence geofence


def _presence():
    _hass, coord, _st = _presence_coord()
    calls: list = []
    coord.handle_geofence_event = lambda pid, zone: calls.append((pid, zone))
    return coord, calls


def _pev(eid, old, new):
    from test_residency_wiring import State

    return SimpleNamespace(data={
        "entity_id": eid,
        "old_state": State(eid, old),
        "new_state": State(eid, new),
    })


def test_geofence_leave_on_zone():
    """home -> StatZon2 kicks the geofence leave (handle_geofence_event with
    the "not_home" string it dispatches on); home -> unknown does not."""
    coord, calls = _presence()
    coord._handle_geofence_change(_pev("person.oji_udezue", "home", ZONE))
    assert calls == [("person.oji_udezue", "not_home")]
    calls.clear()
    coord._handle_geofence_change(_pev("person.oji_udezue", "home", "unknown"))
    assert calls == []


def test_presence_unknown_to_home_arrival_unchanged():
    """The presence F5 arrival (new == home, old != home) is deliberately
    untouched: unknown -> home and StatZon2 -> home both still fire it."""
    coord, calls = _presence()
    coord._handle_geofence_change(_pev("person.oji_udezue", "unknown", "home"))
    coord._handle_geofence_change(_pev("person.oji_udezue", ZONE, "home"))
    assert calls == [("person.oji_udezue", "home"), ("person.oji_udezue", "home")]


# ----------------------------------------------------------- residency parity


def test_residency_parity():
    """ResidencyTracker.on_event on a fixed edge list: the kinds equal the
    hand table of the pre-refactor inline rule (new == home -> arrival;
    old == home and new a real non-home reading -> departure)."""
    oji = "person.oji_udezue"
    edges = [
        ("home", "not_home", KIND_DEPARTURE),
        ("not_home", "home", KIND_ARRIVAL),
        ("home", ZONE, KIND_DEPARTURE),
        (ZONE, "not_home", None),
        ("not_home", "unknown", None),
        ("unknown", "home", KIND_ARRIVAL),
        ("home", "unavailable", None),
        ("unavailable", "home", KIND_ARRIVAL),
        ("home", "work", KIND_DEPARTURE),
        ("work", "home", KIND_ARRIVAL),
    ]
    t = ResidencyTracker(lambda: frozenset({oji}), setup_ts=0.0,
                         boot_window_s=600.0, min_away_s=900.0, recent_events=32)
    got = []
    for i, (old, new, _want) in enumerate(edges):
        ev = t.on_event(oji, old, new, 10_000.0 + 60 * i)
        got.append(None if ev is None else ev.kind)
    assert got == [w for _o, _n, w in edges]
