"""FRIGATE-FACE-MISLABEL-OJI-1 D1 / D2 / D3
(PLANNING_face_trust_home_rule_and_zone_edges.md §1 INV-FACE, §3.1, §3.2).

The operator's rule (2027-01-01, "strict everywhere"): a face naming a
TRACKED RESIDENT counts only while the resident's trust state reads exactly
``home``. Missing / unknown / unavailable / not_home / any named zone /
BLE-overruled home are not home. Known face guests keep today's behaviour.

Each test drives the REAL enclosing method: the census face latch
(``_get_face_recognized_person_names``), the interior body cancel
(``_get_unrecognized_camera_count``), the egress identity resolver
(``EgressDirectionTracker._resolve_egress_face_identity_ex``), the perimeter
D10.5 known-person demote (``_known_identity_for``), the egress mute and the
"Identified: X" naming (``_async_handle_perimeter_trigger``). Oracles are
hand-written literals; only one variable changes per discriminator. Bug
classes guarded: #53 (every site anchored by a named test that goes red when
that one site is neutered), #62 (no source greps), #63 (HOME vs not-not_home
are split by the zone / unknown / missing cases, where they differ).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from test_layer_l4_veto_miss_path import (  # noqa: F401
    FACE_SENSOR,
    NOW,
    _person,
    _site_egress,
    _site_face_latch,
    _world,
)
from test_census_ble_cancel_unrecognized import (
    _StubPersonCoordinator,
    _make_census as _bc_census,
    _make_face_state,
    _make_frigate_camera,
    _make_person_count_state,
    _person as _ble,
    _triple_key_map,
)
from test_egress_identity_producer_d2b import (
    _install_legs,
    _leg,
    _make_census as _eg_census,
    _make_state,
    _make_tracker,
    ura_const,
)
from test_perimeter_fp_gates import (  # noqa: F401 (autouse frozen clock)
    _Census,
    _const as _pconst,
    _perimeter,
)
from test_perimeter_egress_mute_scoped import (
    G5_PR,
    _alert,
    _cross,
    _rig,
    _row,
    clock,  # noqa: F401 (fixture)
)

UTC = timezone.utc
OJI_E = "person.oji_udezue"


def _set_flag(monkeypatch, name, value):
    """Set a rung-1 flag on every const module object the sites under test
    read (harnesses can bind different module objects depending on file
    order), restored by monkeypatch."""
    import sys

    from test_egress_identity_producer_d2b import EgressDirectionTracker, PersonCensus

    mods = {id(ura_const): ura_const, id(_perimeter._const_mod): _perimeter._const_mod}
    for cls in (PersonCensus, EgressDirectionTracker):
        m = getattr(sys.modules.get(cls.__module__), "_ura_const", None)
        if m is not None:
            mods[id(m)] = m
    for m in mods.values():
        monkeypatch.setattr(m, name, value)


# =========================================================================
# D1 — census face latch (site 1) + the predicate
# =========================================================================


def _latch(state, *, pc=None):
    """Drive the real latch for one resident (Oji) whose person.* reads
    ``state`` (None = no person entity). Returns (dropped, census)."""
    persons = [] if state is None else [_person(OJI_E, state, "Oji Udezue")]
    w = _world(persons)
    if pc is not None:
        w.hass.data = {ura_const.DOMAIN: {"person_coordinator": pc}}
    dropped = _site_face_latch(w, "oji_udezue")
    return dropped, w.census


def test_census_face_zone_dropped():
    dropped, census = _latch("StatZon1")
    assert dropped is True
    assert census._face_dropped_by_reason == {"zone": 1}


def test_census_face_unknown_dropped():
    dropped, census = _latch("unknown")
    assert dropped is True
    assert census._face_dropped_by_reason == {"unknown": 1}
    dropped2, _c = _latch("unavailable")
    assert dropped2 is True


def test_census_face_missing_person_dropped():
    """A tracked resident with no person.* (mis-keyed / second install):
    dropped (was fail-open)."""
    dropped, census = _latch(None)
    assert dropped is True
    assert census._face_dropped_by_reason == {"missing": 1}


def test_census_face_home_counted():
    dropped, census = _latch("home")
    assert dropped is False
    assert census._face_dropped_by_reason == {}
    assert census.face_home_veto_reason("oji_udezue") is None


def test_census_face_ble_overrule_dropped():
    """person.* reads home but the person's own BLE overruled it this tick
    (effective state not_home): dropped, reason ble_overrule, and the legacy
    overrule counter still moves."""
    pc = SimpleNamespace(effective_person_state=lambda eid: "not_home")
    dropped, census = _latch("home", pc=pc)
    assert dropped is True
    assert census._face_dropped_by_reason == {"ble_overrule": 1}
    assert census._face_dropped_ble_overrule_count == 1


def test_latch_flag_off_still_requires_home(monkeypatch):
    """CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS False: the overrule is not read
    (raw home + PC says not_home -> counted), but a zone still drops."""
    _set_flag(monkeypatch, "CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS", False)
    pc = SimpleNamespace(effective_person_state=lambda eid: "not_home")
    dropped, _c = _latch("home", pc=pc)
    assert dropped is False
    dropped_zone, census = _latch("StatZon2")
    assert dropped_zone is True
    assert census._face_dropped_by_reason == {"zone": 1}


# =========================================================================
# D2 — interior body cancel (site 2) + the double subtraction
# =========================================================================

KITCHEN = [("Kitchen", "a1")]
AREA_MAP = _triple_key_map([("a1", "Kitchen", "Kitchen")])


def _fresh():
    return datetime.now(UTC) - timedelta(seconds=30)


def _cancel(label, person_state, *, count=1, ble=None, extra_options=None,
            tracked=("person.ziri", "person.oji_udezue")):
    """One Frigate camera in the kitchen with ``count`` bodies and a fresh
    ``label``; ``person_state`` maps person entity -> state; ``ble`` maps
    PC person name -> room. Returns (contribution, census)."""
    info, pcs, face = _make_frigate_camera("kitchen_cam", "a1")
    states = {pcs: _make_person_count_state(count),
              face: _make_face_state(label, last_changed=_fresh())}
    for eid, st in (person_state or {}).items():
        states[eid] = _make_face_state(st)
    pc = _StubPersonCoordinator(
        person_data={name: _ble(room) for name, room in (ble or {}).items()},
        area_id_to_room=AREA_MAP,
    )
    census = _bc_census({info.entity_id: info}, states, person_coordinator=pc,
                        room_config=KITCHEN, tracked=list(tracked),
                        extra_options=extra_options)
    return census._get_unrecognized_camera_count(), census


def test_body_cancel_person_away_no_cancel():
    """count 1, fresh "Ziri", person.ziri not_home -> 1 (develop: 0)."""
    got, census = _cancel("Ziri", {"person.ziri": "not_home"})
    assert got == 1
    assert census._body_cancel_refused_by_reason == {"not_home": 1}


def test_body_cancel_home_cancels():
    """Same camera, person.ziri home -> 0 (the one variable)."""
    got, census = _cancel("Ziri", {"person.ziri": "home"})
    assert got == 0
    assert census._body_cancel_refused_by_reason == {}


def test_body_cancel_zone_no_cancel():
    got, census = _cancel("Ziri", {"person.ziri": "StatZon1"})
    assert got == 1
    assert census._body_cancel_refused_by_reason == {"zone": 1}


def test_body_cancel_unresolved_label_no_cancel():
    """A pass-through label that is not a tracked resident ("Bob") cancels
    nothing; the resident's HOME state is irrelevant to it."""
    got, census = _cancel("Bob", {"person.ziri": "home"})
    assert got == 1
    assert census._body_cancel_refused_by_reason == {"unresolved": 1}


def test_body_cancel_known_guest_keeps_cancel():
    """Operator: face guests keep today's behaviour -> a known guest label
    still cancels one body."""
    got, _c = _cancel("Ojini", {}, extra_options={
        ura_const.CONF_KNOWN_FACE_GUESTS: ["Ojini"]})
    assert got == 0


def test_body_cancel_not_double_with_ble():
    """MEDIUM-3 repro: Oji HOME and BLE-ACTIVE in the kitchen, a guest beside
    him: count 2 + fresh "Oji" -> 1 (develop: 0, the guest hidden)."""
    got, census = _cancel("Oji", {OJI_E: "home"}, count=2,
                          ble={"Oji Udezue": "Kitchen"})
    assert got == 1
    assert census._body_cancel_refused_by_reason == {"ble_already_cancelled": 1}


def test_body_cancel_ble_switch_off_no_skip():
    """BLE cancel switch off: no BLE subtraction follows, so the face cancel
    is not skipped: count 2 + fresh "Oji" (HOME, BLE in the kitchen) -> 1.
    A wrong skip here would leave 2."""
    got, census = _cancel(
        "Oji", {OJI_E: "home"}, count=2, ble={"Oji Udezue": "Kitchen"},
        extra_options={ura_const.CONF_CENSUS_BLE_CANCEL_ENABLED: False})
    assert got == 1
    assert census._body_cancel_refused_by_reason == {}


def test_ble_home_by_area_parity():
    """Counts equal len() of the per-area resident sets; hand oracle."""
    _got, census = _cancel(
        "Bob", {}, ble={"Oji Udezue": "Kitchen", "Ziri": "Kitchen",
                        "Jaya": "Attic"})  # Attic is not a configured room
    sets = census._ble_home_persons_by_area()
    assert sets == {"a1": frozenset({"oji_udezue", "ziri"})}
    assert census._ble_home_by_area() == {"a1": 2}
    assert census._ble_home_by_area() == {a: len(s) for a, s in sets.items()}


def test_boot_unknown_person_no_path_alpha_away():
    """Boot: person.* still unknown. The face neither counts nor cancels a
    body, so the body is unidentified (path alpha needs
    unidentified_count == 0 and cannot fire AWAY on it)."""
    got, census = _cancel("Oji", {OJI_E: "unknown"}, count=1)
    assert got == 1
    assert census._body_cancel_refused_by_reason == {"unknown": 1}


# =========================================================================
# D3 — egress identity (site 3), mute (4b), D10.5 (4), naming (5)
# =========================================================================

EG_NOW = datetime(2026, 8, 28, 12, 0, 0, tzinfo=UTC)


def _egress(person_state, *, pc=None):
    """Two legs agreeing on oji_udezue (different cameras, 0.9) at an exit;
    person.oji_udezue reads ``person_state``; ``pc`` = a person coordinator
    (for the BLE-overrule trust read)."""
    census, hass, st = _eg_census({OJI_E: _make_state(person_state)})
    tracker = _make_tracker(census, hass, interior_stems=["foyer"])
    if pc is not None:
        hass.data[ura_const.DOMAIN]["person_coordinator"] = pc
    _install_legs(census, {
        "front_door": [_leg("sensor.front_door_last_recognized_face", "frigate",
                            "dev_front", "oji_udezue", EG_NOW - timedelta(seconds=100))],
        "foyer": [_leg("sensor.foyer_last_recognized_face", "frigate",
                       "dev_foyer", "oji_udezue", EG_NOW - timedelta(seconds=15))],
    })
    return tracker._resolve_egress_face_identity_ex(
        "binary_sensor.front_door_person_occupancy", EG_NOW, "exit")


def test_egress_veto_zone():
    out = _egress("StatZon1")
    assert out[0] is None
    assert out[3].outcome == "vetoed"
    assert out[3].person_state == "StatZon1"


def test_egress_veto_ble_overrule():
    """person.* reads home but BLE overruled it this tick: vetoed (develop
    attached: its transit test was raw only)."""
    pc = SimpleNamespace(effective_person_state=lambda eid: "not_home")
    out = _egress("home", pc=pc)
    assert out[0] is None and out[3].outcome == "vetoed"
    assert out[3].person_state == "not_home"


def test_egress_attach_home():
    out = _egress("home")
    assert out[0] == "oji_udezue"
    assert out[1] == 0.9
    assert out[3].outcome == "attached"


def test_egress_mute_zone_person_not_qualifying(monkeypatch, clock):  # noqa: F811
    """4b end to end: the transit resolver vetoes a StatZon1 resident, so the
    crossing it emits carries no person_id; the perimeter mute then refuses
    with the veto reason and the G5 alert fires."""
    out = _egress("StatZon1")
    hass, _nm, mgr = _rig(monkeypatch)
    _cross(hass, clock, pid=out[0], conf=out[1])
    assert _alert(mgr) == 1
    assert _row(mgr)["reason"] == "egress_mute_vetoed_unknown"


def test_egress_mute_home_person_mutes(monkeypatch, clock):  # noqa: F811
    out = _egress("home")
    hass, _nm, mgr = _rig(monkeypatch)
    _cross(hass, clock, pid=out[0], conf=out[1])
    assert _alert(mgr) == 0
    assert _row(mgr)["reason"] == "egress_mute_known_resident"


# ---- D10.5 (site 4), per branch

EDGE = datetime(2026, 11, 13, 12, 0, tzinfo=UTC)


class _HomeCensus(_Census):
    """fp_gates fake census with a per-slug home map (the public predicate)."""

    def __init__(self, legs=None, away=None, guests=()):
        super().__init__(legs)
        self.away = dict(away or {})
        self._guests = list(guests)

    def _get_known_face_guests(self):
        return list(self._guests)

    def _canonical_person_slug(self, n):
        return f"guest:{str(n).lower()}" if n in self._guests else str(n).lower()

    def face_home_veto_reason(self, slug):
        assert not str(slug).startswith("guest:"), "guests never consult HOME"
        return self.away.get(str(slug).lower())


def _mgr(census, nonface=None):
    mgr = _perimeter.PerimeterAlertManager.__new__(_perimeter.PerimeterAlertManager)
    mgr.hass = SimpleNamespace(data={_pconst.DOMAIN: {"census": census}})
    mgr._recent_egress_identity = {}
    mgr._nonface_agrees = lambda slug, edge, cam_key="": nonface
    return mgr


def test_d105_egress_event_branch_requires_home():
    for away, want in (({}, ("oji_udezue", 0.9, "egress_event")),
                       ({"oji_udezue": "zone"}, None)):
        mgr = _mgr(_HomeCensus(away=away))
        mgr._recent_egress_identity = {"garage_a": [(EDGE, "oji_udezue", 0.9, False)]}
        assert mgr._known_identity_for("garage_a", EDGE) == want


def test_d105_synthetic_branch_requires_home():
    for away, want in (({}, ("oji_udezue", 0.9, "egress_synthetic+ble")),
                       ({"oji_udezue": "zone"}, None)):
        mgr = _mgr(_HomeCensus(away=away), nonface="ble")
        mgr._recent_egress_identity = {"garage_a": [(EDGE, "oji_udezue", 0.9, True)]}
        assert mgr._known_identity_for("garage_a", EDGE) == want


def test_d105_face_leg_branch_requires_home():
    leg = SimpleNamespace(canonical_slug="oji_udezue", confidence=0.95, last_changed=EDGE)
    low = SimpleNamespace(canonical_slug="oji_udezue", confidence=None, last_changed=EDGE)
    for away, want, want_low in (
        ({}, ("oji_udezue", 0.95, "face_leg"), ("oji_udezue", 0.9, "face+ble")),
        ({"oji_udezue": "zone"}, None, None),
    ):
        assert _mgr(_HomeCensus([leg], away=away))._known_identity_for(
            "garage_a", EDGE) == want
        assert _mgr(_HomeCensus([low], away=away), nonface="ble")._known_identity_for(
            "garage_a", EDGE) == want_low


def test_d105_guest_unchanged():
    """A known face guest demotes exactly as today even while every resident
    is away (the guest path never consults HOME)."""
    mgr = _mgr(_HomeCensus(away={"oji_udezue": "zone", "jaya_udezue": "zone"},
                           guests=["Ojini"]))
    mgr._recent_egress_identity = {"garage_a": [(EDGE, "guest:ojini", 0.9, False)]}
    assert mgr._known_identity_for("garage_a", EDGE) == ("guest:ojini", 0.9, "egress_event")


# ---- naming (site 5)


def _named_alert(monkeypatch, legs, away=None, guests=()):
    """Fire one G5 perimeter alert (no egress crossing, so no mute) with the
    given face legs; return the NM kwargs."""
    census = _HomeCensus(legs, away=away, guests=guests)
    hass, nm, mgr = _rig(monkeypatch, census_obj=census)
    assert _alert(mgr) == 1
    return nm.async_notify.await_args.kwargs


def _leg_now(slug):
    from homeassistant.util import dt as dt_util

    return SimpleNamespace(canonical_slug=slug, confidence=None,
                           last_changed=dt_util.utcnow())


def test_perimeter_name_dropped_when_away(monkeypatch, clock):  # noqa: F811
    kw = _named_alert(monkeypatch, [_leg_now("oji_udezue")], away={"oji_udezue": "zone"})
    assert "Identified:" not in kw["message"], kw["message"]


def test_perimeter_name_kept_when_home(monkeypatch, clock):  # noqa: F811
    kw = _named_alert(monkeypatch, [_leg_now("oji_udezue")])
    assert "Identified: Oji Udezue." in kw["message"], kw["message"]


def test_perimeter_name_guest_kept(monkeypatch, clock):  # noqa: F811
    kw = _named_alert(monkeypatch, [_leg_now("guest:ojini")],
                      away={"oji_udezue": "zone"}, guests=["Ojini"])
    assert "Identified:" in kw["message"], kw["message"]


def test_perimeter_name_severity_unchanged(monkeypatch, clock):  # noqa: F811
    home = _named_alert(monkeypatch, [_leg_now("oji_udezue")])
    away = _named_alert(monkeypatch, [_leg_now("oji_udezue")], away={"oji_udezue": "zone"})
    assert home["severity"] == away["severity"]


# =========================================================================
# Kill switch (FACE_TRUST_REQUIRES_HOME False): develop behaviour
# =========================================================================


def test_kill_switch_byte_identical(monkeypatch, clock):  # noqa: F811
    _set_flag(monkeypatch, "FACE_TRUST_REQUIRES_HOME", False)
    # Site 1: develop veto = raw not_home / overrule only; zone, unknown and
    # missing all count (fail-open).
    assert _latch("StatZon1")[0] is False
    assert _latch("unknown")[0] is False
    assert _latch(None)[0] is False
    assert _latch("not_home")[0] is True
    pc = SimpleNamespace(effective_person_state=lambda eid: "not_home")
    dropped, census = _latch("home", pc=pc)
    assert dropped is True and census._face_dropped_by_reason == {"ble_overrule": 1}
    assert _latch("not_home")[1]._face_dropped_by_reason == {"raw": 1}
    # Site 2: any fresh label cancels; the double subtraction is back.
    assert _cancel("Ziri", {"person.ziri": "not_home"})[0] == 0
    assert _cancel("Bob", {})[0] == 0
    assert _cancel("Oji", {OJI_E: "home"}, count=2, ble={"Oji Udezue": "Kitchen"})[0] == 0
    # Site 3: a zone resident attaches (only raw not_home vetoes), and so
    # does a BLE-overruled home (develop's transit never read the overrule).
    assert _egress("StatZon1")[0] == "oji_udezue"
    assert _egress("home", pc=pc)[0] == "oji_udezue"
    assert _egress("not_home")[3].outcome == "vetoed"
    # Site 4: a zone resident demotes.
    mgr = _mgr(_HomeCensus(away={"oji_udezue": "zone"}))
    mgr._recent_egress_identity = {"garage_a": [(EDGE, "oji_udezue", 0.9, False)]}
    assert mgr._known_identity_for("garage_a", EDGE) == ("oji_udezue", 0.9, "egress_event")
    # Site 5: the away resident is named.
    kw = _named_alert(monkeypatch, [_leg_now("oji_udezue")], away={"oji_udezue": "zone"})
    assert "Identified: Oji Udezue." in kw["message"]


# =========================================================================
# Review fix-ups (A-3, C 06b / 10c / 20 / 21, B kill-switch surfaces)
# =========================================================================


def _egress_slug(slug, person_states=None, *, raising=False):
    """Two agreeing legs on ``slug`` at an exit (as ``_egress``); with
    ``raising`` the census decision read raises."""
    census, hass, st = _eg_census(dict(person_states or {}))
    tracker = _make_tracker(census, hass, interior_stems=["foyer"])
    if raising:
        def _boom(_slug):
            raise RuntimeError("census read failed")
        census.face_home_decision = _boom
    _install_legs(census, {
        "front_door": [_leg("sensor.front_door_last_recognized_face", "frigate",
                            "dev_front", slug, EG_NOW - timedelta(seconds=100))],
        "foyer": [_leg("sensor.foyer_last_recognized_face", "frigate",
                       "dev_foyer", slug, EG_NOW - timedelta(seconds=15))],
    })
    return tracker._resolve_egress_face_identity_ex(
        "binary_sensor.front_door_person_occupancy", EG_NOW, "exit")


def test_egress_census_error_fails_closed_for_resident():
    """A-3: person.oji_udezue reads home but the census decision read raises
    -> vetoed (develop would attach: its raw veto sees home)."""
    out = _egress_slug("oji_udezue", {OJI_E: _make_state("home")}, raising=True)
    assert out[0] is None
    assert out[3].outcome == "vetoed"
    # Control: the same crossing with a working read attaches.
    assert _egress_slug("oji_udezue", {OJI_E: _make_state("home")})[0] == "oji_udezue"


def test_egress_census_error_kill_switch_attaches(monkeypatch):
    """Rule off: the failing census read is never consulted (develop)."""
    _set_flag(monkeypatch, "FACE_TRUST_REQUIRES_HOME", False)
    out = _egress_slug("oji_udezue", {OJI_E: _make_state("home")}, raising=True)
    assert out[0] == "oji_udezue"


def test_egress_non_resident_slug_attaches():
    """C 06b: a face slug with no tracked resident (a known guest / any
    non-resident) keeps today's path: it attaches, it is never vetoed by
    the home rule (it has no person.* to read home)."""
    for slug in ("guest:ojini", "bob_visitor"):
        out = _egress_slug(slug)
        assert out[0] == slug, (slug, out)
        assert out[3].outcome == "attached"


class _RaisingHomeCensus(_HomeCensus):
    def face_home_veto_reason(self, slug):
        raise RuntimeError("census read failed")


def test_d105_census_error_refuses_demote():
    """C 10c: the census predicate raises for a tracked resident -> the
    D10.5 demote is refused (develop / a working home read: demoted)."""
    mgr = _mgr(_RaisingHomeCensus())
    mgr._recent_egress_identity = {"garage_a": [(EDGE, "oji_udezue", 0.9, False)]}
    assert mgr._known_identity_for("garage_a", EDGE) is None
    ok = _mgr(_HomeCensus())
    ok._recent_egress_identity = {"garage_a": [(EDGE, "oji_udezue", 0.9, False)]}
    assert ok._known_identity_for("garage_a", EDGE) == ("oji_udezue", 0.9, "egress_event")


def test_perimeter_name_skipped_on_census_error(monkeypatch, clock):  # noqa: F811
    """C 10c: the same read failure drops the 'Identified:' name."""
    census = _RaisingHomeCensus([_leg_now("oji_udezue")])
    hass, nm, mgr = _rig(monkeypatch, census_obj=census)
    assert _alert(mgr) == 1
    msg = nm.async_notify.await_args.kwargs["message"]
    assert "Identified:" not in msg, msg


def _persons_in_house_attrs(census):
    """Read URAPersonsInHouseSensor attributes off a real census."""
    import importlib

    s = importlib.import_module("custom_components.universal_room_automation.sensor")
    sen = s.URAPersonsInHouseSensor.__new__(s.URAPersonsInHouseSensor)
    sen.hass = SimpleNamespace(data={s.DOMAIN: {"census": census}})
    return s, sen.extra_state_attributes


@pytest.mark.asyncio
async def test_sensor_counters_carry_and_reset_per_tick():
    """C 20 / 21: after a real census update in which a refused body cancel
    happens (person.ziri not_home), the Persons In House sensor carries
    body_cancel_refused_by_reason {'not_home': 1}; a latch drop in the same
    tick shows in face_dropped_by_reason. The next update, with Ziri home
    and no latch drop, shows both empty (per-tick reset)."""
    _got, census = _cancel("Ziri", {"person.ziri": "not_home"})
    await census.async_update_census()
    # A latch drop in the same tick (the latch itself is anchored by
    # test_census_face_zone_dropped); here only the surface is under test.
    census._face_dropped_by_reason = {"zone": 1}
    _s, attrs = _persons_in_house_attrs(census)
    assert attrs["body_cancel_refused_by_reason"] == {"not_home": 1}
    assert attrs["face_dropped_by_reason"] == {"zone": 1}
    get = census.hass.states.get
    home = _make_face_state("home")
    census.hass.states.get = lambda eid: home if eid == "person.ziri" else get(eid)
    await census.async_update_census()
    _s, attrs = _persons_in_house_attrs(census)
    assert attrs["body_cancel_refused_by_reason"] == {}
    assert attrs["face_dropped_by_reason"] == {}


@pytest.mark.asyncio
async def test_sensor_counters_absent_with_kill_switch(monkeypatch):
    """B: rule off -> the two new attributes are not published."""
    _got, census = _cancel("Ziri", {"person.ziri": "not_home"})
    await census.async_update_census()
    s, _a = _persons_in_house_attrs(census)
    _set_flag(monkeypatch, "FACE_TRUST_REQUIRES_HOME", False)
    import sys
    monkeypatch.setattr(sys.modules[f"{s.__package__}.const"],
                        "FACE_TRUST_REQUIRES_HOME", False)
    _s, attrs = _persons_in_house_attrs(census)
    assert "face_dropped_by_reason" not in attrs
    assert "body_cancel_refused_by_reason" not in attrs
    assert "face_dropped_ble_overrule_count" in attrs  # the rest unchanged


def test_ble_home_by_area_kill_switch_counts_persons(monkeypatch):
    """B: rule off -> develop's per-person count: two person_coordinator
    entries that share one slug ('Ziri' and 'person.ziri') count 2 in the
    area (rule on: one resident, 1)."""
    _got, census = _cancel("Bob", {}, ble={"Ziri": "Kitchen", "person.ziri": "Kitchen"})
    assert census._ble_home_by_area() == {"a1": 1}
    _set_flag(monkeypatch, "FACE_TRUST_REQUIRES_HOME", False)
    assert census._ble_home_by_area() == {"a1": 2}
