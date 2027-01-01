"""PERIMETER-VISIT-SWALLOWS-NEW-ARRIVAL-1: a new arrival inside an open visit
sends one follow-up.

Plan: docs/planning/PLANNING_perimeter_visit_new_arrival.md (D0-D4).
Bug classes guarded: #53 (far-check computed but not consumed at the gate /
vehicle branch), #62 (no source greps: every test drives the real
`_async_handle_perimeter_trigger` / `_async_handle_vehicle_trigger` on a real
`PerimeterAlertManager` with a real `ExteriorTrackLinker` carrying the real
const ring), #63 (knobs pinned as literals, never the imported constants).

Oracles are hand-derived from the operator-ratified ring (const.py
EXTERIOR_ADJACENCY_GRAPH, symmetrized), written out here as literals:
  g5_bullet      ~ doorbell_lite, rear_ptz, armcrest, back_yard
  front_side_ptz ~ madrone_g6_entry, rear_ptz, utilities_ptz, front_door_aerial
  rear_ptz       ~ front_side_ptz, g5_bullet, doorbell_lite
  pool_equipment ~ hot_tub, madroneptultra
  front_door_aerial ~ front_side_ptz, madrone_g6_entry, utilities_ptz,
                      sonoffwindow
A follow-up goes out when the camera is not in the visit's PERSON set and (at
reach 2) none of its neighbours is; at most 1 per camera, 2 per visit.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import test_perimeter_alert_nm_routing as _nmr
from test_perimeter_alert_nm_routing import (  # noqa: E402
    PerimeterAlertManager,
    Severity,
    _const,
    _make_hass,
    _perimeter,
)

_ura_path = os.path.join(
    os.path.dirname(__file__), "..", "..",
    "custom_components", "universal_room_automation",
)
_ETL_NAME = "custom_components.universal_room_automation.exterior_track_linker"
if _ETL_NAME in sys.modules:
    _etl = sys.modules[_ETL_NAME]
else:  # same loader pattern as test_exterior_cycle2 (shares the module)
    _spec = importlib.util.spec_from_file_location(
        _ETL_NAME, os.path.join(_ura_path, "exterior_track_linker.py"),
    )
    _etl = importlib.util.module_from_spec(_spec)
    sys.modules[_ETL_NAME] = _etl
    _spec.loader.exec_module(_etl)

# The Madrone cameras these tests use (perimeter config, no egress roles).
MADRONE = [
    "g5_bullet", "doorbell_lite", "rear_ptz", "front_side_ptz",
    "pool_equipment", "front_door_aerial", "utilities_ptz", "armcrest",
    "sonoffwindow", "madrone_g6_entry",
]
FRIENDLY = {
    "g5_bullet": "G5 Bullet", "front_side_ptz": "Front Side PTZ",
    "pool_equipment": "Pool Equipment", "rear_ptz": "Rear PTZ",
    "front_door_aerial": "Front Door Aerial",
}
# 12-31 founding case, CST wall clock (tz-aware; HH:MM read off it).
CST = timezone(timedelta(hours=-6))
T0 = datetime(2026, 12, 31, 8, 5, 34, tzinfo=CST)
PERSON_TITLE = "Perimeter Alert — Person, now also at {}"
CAR_TITLE = "Perimeter Alert — Car arrived at {}"
FAR_TITLE = "Perimeter: far sighting not alerted"


def P(cam: str) -> str:
    return f"binary_sensor.{cam}_person_occupancy"


def V(cam: str, leg: str = "") -> str:
    return f"binary_sensor.{cam}_vehicle_detected{leg}"


class _Clock:
    def __init__(self) -> None:
        self.t = T0

    def now(self) -> datetime:
        return self.t

    def utcnow(self) -> datetime:
        return self.t.astimezone(timezone.utc)

    def at(self, seconds: float) -> datetime:
        self.t = T0 + timedelta(seconds=seconds)
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(
        _perimeter, "dt_util", SimpleNamespace(now=c.now, utcnow=c.utcnow),
    )
    return c


@pytest.fixture
def knobs(monkeypatch):
    """Shipped defaults as literals (a test importing the constants would
    move with a mutation of them)."""
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_GAP_S", 900)
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_MAX_S", 3600)
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_MIN_SEVERITY", "HIGH")
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_STORM_ALARM", 6)
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT", 2)
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_PERSON_REACH", 2)
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_VEHICLE_REACH", 2)
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_PER_CAMERA", 1)
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_FAR_UNALERTED_RENOTIFY_S", 86400)
    # Vehicle hours as live at Madrone (options 23-05) are set per rig.
    return monkeypatch


class _LinkerHass:
    def __init__(self) -> None:
        self.data: dict = {}
        self.bus = MagicMock()
        self.bus.async_listen = MagicMock(return_value=lambda: None)

    def async_create_task(self, coro):
        return asyncio.get_running_loop().create_task(coro)


def _linker(cameras=MADRONE):
    lk = _etl.ExteriorTrackLinker(_LinkerHass())  # const ring installed
    lk.set_allowed_cameras(set(cameras))
    return lk


async def _setup(house_state="away", cameras=MADRONE, linker="const",
                 hours=(23, 5), snapshot_offset_s=0):
    hass, nm = _make_hass(
        house_state=house_state,
        perimeter_cameras=[f"camera.{c}" for c in cameras],
        snapshot_offset_s=snapshot_offset_s,
    )
    entry = hass.config_entries.async_entries.return_value[0]
    entry.options[_const.CONF_PERIMETER_VEHICLE_HOURS_START] = hours[0]
    entry.options[_const.CONF_PERIMETER_VEHICLE_HOURS_END] = hours[1]
    for cam, name in FRIENDLY.items():
        hass._states[f"camera.{cam}"] = SimpleNamespace(
            state="idle", attributes={
                "friendly_name": name,
                "entity_picture": f"/api/camera_proxy/camera.{cam}",
            },
        )
    lk = _linker(cameras) if linker == "const" else linker
    if lk is not None:
        hass.data[_const.DOMAIN]["exterior_track_linker"] = lk
    mgr = PerimeterAlertManager(hass)
    await mgr.async_setup()
    hass.async_create_task = (
        lambda coro, *a, **k: asyncio.get_running_loop().create_task(coro)
    )
    rows: list[tuple[str, dict]] = []
    _orig = mgr._record_gate

    def _rec(cam_key, d):
        rows.append((cam_key, d))
        _orig(cam_key, d)
    mgr._record_gate = _rec
    mgr._setup_time = T0 - timedelta(minutes=10)
    return SimpleNamespace(hass=hass, nm=nm, mgr=mgr, lk=lk, rows=rows)


def _visit_rows(r, cam=None):
    return [d for k, d in r.rows
            if d.get("gate") == "visit" and (cam is None or k == cam)]


def _calls(r):
    return [c.kwargs for c in r.nm.async_notify.await_args_list]


def _alerts(r):
    """Phone-reaching perimeter alerts (excludes the D4 / D6 trip-wires)."""
    return [k for k in _calls(r) if k.get("hazard_type") is not None]


def _tripwires(r):
    return [k for k in _calls(r) if k.get("title") == FAR_TITLE]


def _run(coro, timeout=20.0):
    """asyncio.run with a bound: a regression that strands a gated dispatch
    fails the test instead of hanging the run."""
    async def _bounded():
        return await asyncio.wait_for(coro, timeout)
    return asyncio.run(_bounded())


async def _spin(n=20):
    for _ in range(n):
        await asyncio.sleep(0)


def _gated_notify(block: dict[int, object]):
    """async_notify whose Nth call waits on its own Event, then raises if the
    mapped value is an exception."""
    gates = {n: asyncio.Event() for n in block}
    calls = {"n": 0}

    async def _notify(**kwargs):
        calls["n"] += 1
        n = calls["n"]
        if n in gates:
            await gates[n].wait()
            if isinstance(block[n], BaseException):
                raise block[n]
    return gates, AsyncMock(side_effect=_notify)


async def _open_visit(r, clock, cam="g5_bullet", track=("doorbell_lite",)):
    """Opener at T0 on `cam`, optionally after a linked person track."""
    for i, hop in enumerate(track):
        r.lk.observe(hop, "person", None, 0.9, None,
                     T0 - timedelta(seconds=30 * (len(track) - i)))
    if track:
        r.lk.observe(cam, "person", None, 0.9, None, T0)
    clock.at(0)
    await r.mgr._async_handle_perimeter_trigger(P(cam))
    assert r.mgr._visit is not None, "opener did not open a visit"


# ---------------------------------------------------------------------------
# D0
# ---------------------------------------------------------------------------

def test_seam_graph_sonoffwindow_node():
    lk = _linker()
    assert lk.in_graph("sonoffwindow") is True
    assert lk.adjacent_cameras("sonoffwindow") == {"front_door_aerial", "utilities_ptz"}
    # front_door_aerial <-> utilities_ptz (the old ring edge) stays a skip.
    assert "utilities_ptz" in lk.adjacent_cameras("front_door_aerial")
    assert lk.seam_count == 23
    assert lk.graph_covers_any({"sonoffwindow"}) is True
    assert lk.graph_covers_any({"wigton_drive", "wigton_porch"}) is False
    assert lk.in_graph("garage_a_2") is False


def test_sonoffwindow_key_is_graph_key(clock, knobs):
    async def body():
        r = await _setup()
        return r.mgr._camera_key_for_sensor(P("sonoffwindow"))
    assert _run(body()) == "sonoffwindow"


def test_seam_validator_accepts_const_graph():
    """The operator's 14-camera ring + 9 skips (hand-written) validates, and
    its edge set IS the const graph's (so a seam file written from the ring
    reproduces D0 exactly)."""
    from custom_components.universal_room_automation.exterior_seams import (
        SEAM_SCHEMA_VERSION, build_edges, validate_seam_spec,
    )
    ring = ["front_side_ptz", "madrone_g6_entry", "front_door_aerial",
            "sonoffwindow", "utilities_ptz", "madroneptultra", "pool_equipment",
            "hot_tub", "reolinkstudybporchptz", "armcrest", "back_yard",
            "g5_bullet", "doorbell_lite", "rear_ptz"]
    skips = [["front_side_ptz", "utilities_ptz"],
             ["front_door_aerial", "front_side_ptz"],
             ["madrone_g6_entry", "utilities_ptz"],
             ["front_door_aerial", "utilities_ptz"],
             ["armcrest", "hot_tub"], ["back_yard", "hot_tub"],
             ["armcrest", "doorbell_lite"], ["armcrest", "g5_bullet"],
             ["g5_bullet", "rear_ptz"]]
    spec = {"schema_version": SEAM_SCHEMA_VERSION, "ring": ring, "skips": skips}
    errs, _warns = validate_seam_spec(spec, None)
    assert errs == []
    const_edges = {
        tuple(sorted((a, b)))
        for a, n in _const.EXTERIOR_ADJACENCY_GRAPH.items() for b in n
    }
    assert {tuple(sorted(e)) for e in build_edges(spec)} == const_edges
    assert len(const_edges) == 23


# ---------------------------------------------------------------------------
# D1 — person follow-up
# ---------------------------------------------------------------------------

def test_visit_followup_far_camera_sends_once(clock, knobs):
    """Founding case, person half: visit on g5_bullet (track doorbell_lite ->
    g5_bullet), person on front_side_ptz at +5 min -> one follow-up; a later
    sighting there (after the 300 s cooldown) folds `followup_camera_used`."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        clock.at(300)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        clock.at(610)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        return r
    r = _run(body())
    alerts = _alerts(r)
    assert len(alerts) == 2
    fu = alerts[1]
    assert fu["title"] == PERSON_TITLE.format("Front Side PTZ")
    assert fu["severity"] == Severity.CRITICAL
    assert fu["hazard_type"] == "exterior_person"
    assert fu["route_reason"] == "visit_followup_person"
    assert fu["location"] == P("front_side_ptz")
    assert fu["message"].split("\n")[0] == (
        "Now also at Front Side PTZ · 08:10 · same visit as the G5 Bullet "
        "alert at 08:05."
    )
    rows = _visit_rows(r, "front_side_ptz")
    assert [d["reason"] for d in rows] == ["followup", "followup_camera_used"]
    assert rows[0]["suppressed"] is False
    st = r.mgr.visit_stats()
    assert st["visit_followups_person"] == 1
    assert st["visit_far_unalerted"] == 0
    assert "front_side_ptz" in st["visit_open"]["cameras_seen"]
    assert _tripwires(r) == []


def test_visit_followup_second_leg_no_dispatch_no_row(clock, knobs):
    """M3: the second NVR leg of the same edge, while the first leg's
    follow-up is in flight, makes no dispatch and writes no gate row."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        gates, r.nm.async_notify = _gated_notify({1: None})
        clock.at(300)
        first = asyncio.create_task(
            r.mgr._async_handle_perimeter_trigger(P("front_side_ptz")))
        await _spin()
        n_rows = len(_visit_rows(r, "front_side_ptz"))
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz") + "_2")
        after = len(_visit_rows(r, "front_side_ptz"))
        gates[1].set()
        await first
        return r, n_rows, after
    r, n_rows, after = _run(body())
    assert n_rows == 1 and after == 1
    # The gated mock replaced the opener's: it saw the follow-up only.
    assert r.nm.async_notify.await_count == 1


def test_visit_followup_adjacent_walk_stays_folded(clock, knobs):
    """Walk g5 -> rear_ptz -> front_side_ptz (20 s apart) sends 0; a jump
    g5 -> front_side_ptz sends 1 (discriminates a broken adjacency read
    from a broken cap)."""
    async def walk(seq):
        r = await _setup()
        await _open_visit(r, clock, track=())
        for t, cam in seq:
            clock.at(t)
            await r.mgr._async_handle_perimeter_trigger(P(cam))
        return r
    walked = _run(walk([(20, "rear_ptz"), (40, "front_side_ptz")]))
    jumped = _run(walk([(40, "front_side_ptz")]))
    assert len(_alerts(walked)) == 1
    assert [d["reason"] for d in _visit_rows(walked)] == ["folded", "folded"]
    assert len(_alerts(jumped)) == 2
    assert walked.mgr.visit_stats()["visit_followups_person"] == 0
    assert jumped.mgr.visit_stats()["visit_followups_person"] == 1


def test_visit_followup_track_seed_at_accept(clock, knobs):
    """L5: the opener's track front_side_ptz -> rear_ptz -> g5_bullet seeds
    the person set, so front_door_aerial (adjacent to front_side_ptz, not to
    g5_bullet) folds. Without the seed it would be far and alert.
    (The plan's doorbell_lite example does not discriminate: doorbell_lite is
    itself adjacent to g5_bullet.)"""
    async def body(track):
        r = await _setup()
        await _open_visit(r, clock, track=track)
        clock.at(120)
        await r.mgr._async_handle_perimeter_trigger(P("front_door_aerial"))
        return r
    seeded = _run(body(("front_side_ptz", "rear_ptz")))
    bare = _run(body(()))
    assert seeded.mgr.visit_stats()["visit_open"]["cameras_seen"] == [
        "front_door_aerial", "front_side_ptz", "g5_bullet", "rear_ptz"]
    assert len(_alerts(seeded)) == 1
    assert [d["reason"] for d in _visit_rows(seeded, "front_door_aerial")] == ["folded"]
    assert len(_alerts(bare)) == 2


def test_visit_followup_visit_cap_concurrent(clock, knobs):
    """MAX=1, far sightings on front_side_ptz and pool_equipment at once:
    one dispatch, one `followup_visit_cap` row, visit_far_unalerted 1, one
    D4 MEDIUM."""
    knobs.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT", 1)

    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        gates, r.nm.async_notify = _gated_notify({1: None})
        clock.at(300)
        a = asyncio.create_task(
            r.mgr._async_handle_perimeter_trigger(P("front_side_ptz")))
        await _spin()
        clock.at(301)
        await r.mgr._async_handle_perimeter_trigger(P("pool_equipment"))
        gates[1].set()
        await a
        await _spin()
        return r
    r = _run(body())
    locs = [k["location"] for k in _alerts(r)]  # after the opener
    assert locs == [P("front_side_ptz")]
    assert [d["reason"] for d in _visit_rows(r, "pool_equipment")] == [
        "followup_visit_cap"]
    assert r.mgr.visit_stats()["visit_far_unalerted"] == 1
    tw = _tripwires(r)
    assert len(tw) == 1 and tw[0]["severity"] == Severity.MEDIUM
    assert "followup_visit_cap" in tw[0]["message"]
    assert "pool_equipment" in tw[0]["message"]


def test_visit_followup_failed_dispatch_releases(clock, knobs):
    """A failed follow-up releases its reservation; the next sighting on that
    camera sends one."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        r.nm.async_notify = AsyncMock(side_effect=[RuntimeError("down"), None])
        clock.at(300)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        v = r.mgr._visit
        released = (dict(v["followup_cameras"]), v["followup_count"])
        clock.at(310)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        return r, released
    r, released = _run(body())
    assert released == ({}, 0)
    assert r.nm.async_notify.await_count == 2
    assert r.mgr.visit_stats()["visit_followups_person"] == 1
    assert r.mgr._visit["followup_count"] == 1


def test_visit_followup_held_sighting_far_check(clock, knobs):
    """M2 (opener succeeds): a far sighting held during the pending opener
    becomes a follow-up once the opener lands."""
    async def body():
        r = await _setup()
        r.lk.observe("doorbell_lite", "person", None, 0.9, None, T0 - timedelta(seconds=30))
        r.lk.observe("g5_bullet", "person", None, 0.9, None, T0)
        gates, r.nm.async_notify = _gated_notify({1: None})
        clock.at(0)
        a = asyncio.create_task(r.mgr._async_handle_perimeter_trigger(P("g5_bullet")))
        await _spin()
        clock.at(5)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        assert r.mgr._visit_pending["held"]["camera"] == "front_side_ptz"
        gates[1].set()
        await a
        await _spin(40)
        return r
    r = _run(body())
    alerts = _alerts(r)
    assert [k["location"] for k in alerts] == [P("g5_bullet"), P("front_side_ptz")]
    assert alerts[1]["title"] == PERSON_TITLE.format("Front Side PTZ")
    assert r.mgr.visit_stats()["visit_followups_person"] == 1


def test_visit_followup_held_after_breakthrough_far_check(clock, knobs):
    """M2 (second site): the HIGH opener fails, a CRITICAL break-through
    already opened the visit; the far held sighting becomes a follow-up
    instead of folding."""
    async def body():
        r = await _setup(house_state="home_day")
        gates, r.nm.async_notify = _gated_notify({1: RuntimeError("down")})
        clock.at(0)
        a = asyncio.create_task(r.mgr._async_handle_perimeter_trigger(P("g5_bullet")))
        await _spin()
        clock.at(5)
        await r.mgr._async_handle_perimeter_trigger(P("pool_equipment"))  # held
        r.hass.data[_const.DOMAIN]["coordinator_manager"].house_state = "away"
        clock.at(10)
        await r.mgr._async_handle_perimeter_trigger(P("rear_ptz"))  # breakthrough
        gates[1].set()
        await a
        await _spin(40)
        return r
    r = _run(body())
    locs = [k["location"] for k in _alerts(r)]
    assert locs == [P("g5_bullet"), P("rear_ptz"), P("pool_equipment")]
    assert _alerts(r)[2]["title"] == PERSON_TITLE.format("Pool Equipment")


def test_visit_followup_egress_realert(clock, knobs):
    """An egress late re-alert on front_door_aerial with the visit at
    g5_bullet sends one follow-up (same predicate)."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        clock.at(200)
        await r.mgr._async_handle_perimeter_trigger(
            P("front_door_aerial"), egress_realert=True)
        return r
    r = _run(body())
    alerts = _alerts(r)
    assert len(alerts) == 2
    assert alerts[1]["title"] == PERSON_TITLE.format("Front Door Aerial")


def test_visit_followup_off_no_map(clock, knobs):
    """A house whose cameras are not in the graph: no follow-ups, fold rows
    say `followup_off_no_map`, dispatches identical to MAX=0."""
    cams = ["wig_drive", "wig_porch", "wig_gate"]

    async def body():
        r = await _setup(cameras=cams)
        clock.at(0)
        await r.mgr._async_handle_perimeter_trigger(P("wig_drive"))
        clock.at(60)
        await r.mgr._async_handle_perimeter_trigger(P("wig_porch"))
        clock.at(120)
        await r.mgr._async_handle_perimeter_trigger(P("wig_gate"))
        return r
    on = _run(body())
    knobs.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT", 0)
    off = _run(body())
    assert [k["location"] for k in _calls(on)] == [k["location"] for k in _calls(off)] == [
        P("wig_drive")]
    assert [d["reason"] for d in _visit_rows(on)] == [
        "followup_off_no_map", "followup_off_no_map"]
    st = on.mgr.visit_stats()
    assert st["visit_followups_off_no_map"] == 2
    assert st["visit_far_unalerted"] == 0


def test_visit_followup_lookup_failed_counted(clock, knobs):
    """The graph lookup raises -> fold `followup_lookup_failed`, counted,
    one D4 MEDIUM; a missing linker is the same outcome."""
    class _Broken:
        tracking_enabled = True
        smart_alerts_enabled = True

        def graph_covers_any(self, _c):
            return True

        def in_graph(self, _c):
            raise RuntimeError("graph gone")

        def __getattr__(self, name):
            return MagicMock(return_value=None)

    async def body(linker):
        r = await _setup(linker=linker)
        clock.at(0)
        await r.mgr._async_handle_perimeter_trigger(P("g5_bullet"))
        clock.at(60)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        await _spin()
        return r
    for lk in (_Broken(), None):
        r = _run(body(lk))
        assert [d["reason"] for d in _visit_rows(r, "front_side_ptz")] == [
            "followup_lookup_failed"]
        assert r.mgr.visit_stats()["visit_far_unalerted"] == 1
        assert len(_alerts(r)) == 1
        assert len(_tripwires(r)) == 1


def test_visit_followup_person_reach_one(clock, knobs):
    """PERSON_REACH=1: rear_ptz (adjacent to the visit, not in it) is a
    follow-up; at reach 2 it folds."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock, track=())
        clock.at(60)
        await r.mgr._async_handle_perimeter_trigger(P("rear_ptz"))
        return r
    assert len(_alerts(_run(body()))) == 1
    knobs.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_PERSON_REACH", 1)
    assert len(_alerts(_run(body()))) == 2


def test_visit_followup_kill_switch_byte_identical(clock, knobs):
    """MAX_PER_VISIT=0: the founding script gives exactly the pre-cycle
    output (hand-derived): the opener only, every person sighting a plain
    `folded` row with only the three pre-cycle inputs, no vehicle row, no
    vehicle dispatch, no trip-wire, cameras_seen not seeded."""
    knobs.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT", 0)

    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        clock.at(310)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        for t in (346, 406, 466):
            clock.at(t)
            await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        await _spin()
        return r
    r = _run(body())
    assert [k["location"] for k in _calls(r)] == [P("g5_bullet")]
    rows = _visit_rows(r)
    assert [d["reason"] for d in rows] == ["folded"] * 3
    for d in rows:
        assert set(d["inputs"]) == {
            "visit_opened_at", "visit_max_severity", "visit_folded_count"}
    assert r.mgr._visit["cameras_seen"] == {"g5_bullet", "front_side_ptz"}
    assert r.mgr._last_vehicle_alert == {}


# ---------------------------------------------------------------------------
# D2 — car follow-up
# ---------------------------------------------------------------------------

def test_vehicle_followup_founding_case(clock, knobs):
    """12-31 replay: g5_bullet visit 08:05:34, Protect vehicle edge on
    front_side_ptz 08:10:44 -> one "Car arrived at Front Side PTZ";
    persons there at 08:11-08:13 fold `followup_camera_used`. Visit total 2."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        clock.at(310)  # 08:10:44
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        after_car = set(r.mgr._visit["cameras_seen"])
        assert r.mgr._visit["last_seen_at"] == T0  # a car never extends it
        for t in (346, 406, 466):  # 08:11:20, 08:12:20, 08:13:20
            clock.at(t)
            await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        await _spin()
        return r, after_car
    r, after_car = _run(body())
    # M1: the car did not grow the person set.
    assert after_car == {"doorbell_lite", "g5_bullet"}
    alerts = _alerts(r)
    assert len(alerts) == 2
    car = alerts[1]
    assert car["title"] == CAR_TITLE.format("Front Side PTZ")
    assert car["severity"] == Severity.CRITICAL
    assert car["hazard_type"] == "exterior_person"
    assert car["route_reason"] == "visit_followup_vehicle"
    assert car["location"] == "front_side_ptz"
    assert "snapshot_path" in car and "snapshot_url" in car
    assert car["message"].split("\n")[0] == (
        "Car arrived at Front Side PTZ at 08:10 during the visit that started "
        "at G5 Bullet 08:05."
    )
    rows = _visit_rows(r, "front_side_ptz")
    assert [d["reason"] for d in rows] == ["followup"] + ["followup_camera_used"] * 3
    assert rows[0]["inputs"]["followup_kind"] == "vehicle"
    st = r.mgr.visit_stats()
    assert st["visit_followups_vehicle"] == 1 and st["visit_followups_person"] == 0
    assert st["visit_far_unalerted"] == 0
    assert r.mgr._last_vehicle_alert.get("front_side_ptz") is not None
    # Both phone-reaching sends count toward the D6 storm trip-wire.
    assert len(r.mgr._storm_dispatch_times) == 2
    # The car follow-up does not extend the visit (person-driven lifetime).
    assert r.mgr._visit["max_severity_sent"] == Severity.CRITICAL


def test_vehicle_followup_deep_night_unchanged(clock, knobs):
    """The same car edge at 23:30 while away takes the deep-night alert
    (exterior_vehicle) and writes no follow-up row (H1)."""
    async def body():
        r = await _setup()
        clock.t = datetime(2026, 12, 31, 23, 25, 0, tzinfo=CST)
        base = clock.t
        r.mgr._setup_time = base - timedelta(minutes=10)
        await r.mgr._async_handle_perimeter_trigger(P("g5_bullet"))
        clock.t = base + timedelta(minutes=5)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        await _spin()
        return r
    r = _run(body())
    alerts = _alerts(r)
    assert [k["hazard_type"] for k in alerts] == ["exterior_person", "exterior_vehicle"]
    assert alerts[1]["title"] == "Perimeter Alert — Vehicle (deep-night)"
    assert _visit_rows(r, "front_side_ptz") == []
    assert r.mgr.visit_stats()["visit_followups_vehicle"] == 0


def test_vehicle_dispatch_lift_byte_identical(clock, knobs):
    """M4: the deep-night path after the lift emits exactly these kwargs
    (hand-written oracle of the pre-lift closure) and stamps exactly this
    state; the delayed path prunes its handle."""
    async def body(offset):
        hass, nm = _make_hass(house_state="away", snapshot_offset_s=offset)
        mgr = PerimeterAlertManager(hass)
        await mgr.async_setup()
        base = datetime(2026, 8, 6, 2, 30, 0, tzinfo=timezone.utc)
        clock.t = base
        mgr._setup_time = base - timedelta(minutes=5)
        _nmr._scheduled.clear()
        await mgr._async_handle_vehicle_trigger(
            "binary_sensor.front_yard_vehicle_detected")
        for delay, cb in list(_nmr._scheduled):
            cb(base)
        _nmr._scheduled.clear()
        await _spin()
        return mgr, nm, base
    mgr, nm, base = _run(body(0))
    assert nm.async_notify.await_count == 1
    kw = nm.async_notify.await_args.kwargs
    assert kw == {
        "coordinator_id": "perimeter_alert",
        "severity": Severity.HIGH,
        "title": "Perimeter Alert — Vehicle (deep-night)",
        "message": ("Vehicle detected on front_yard at 02:30:00 (deep-night, "
                    "house_state=away)."),
        "hazard_type": "exterior_vehicle",
        "location": "front_yard",
        "snapshot_url": kw["snapshot_url"],
        "snapshot_path": None,
    }
    assert mgr._last_vehicle_alert == {"front_yard": base}
    assert mgr._vehicle_in_flight == set()
    # C-H7: the deep-night alert is not a visit dispatch (storm untouched).
    assert mgr._storm_dispatch_times == []
    assert mgr.visit_stats()["visit_followups_vehicle"] == 0


def test_vehicle_followup_two_legs_one_dispatch(clock, knobs):
    """H1: Protect and Frigate legs of one car 50 ms apart -> one dispatch."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        gates, r.nm.async_notify = _gated_notify({1: None})
        clock.at(310)
        a = asyncio.create_task(r.mgr._async_handle_vehicle_trigger(V("front_side_ptz")))
        await _spin()
        clock.at(310.05)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz", "_2"))
        gates[1].set()
        await a
        return r
    r = _run(body())
    assert len(_alerts(r)) == 1  # the gated mock only (opener before it)
    assert _alerts(r)[0]["title"] == CAR_TITLE.format("Front Side PTZ")
    assert [d["reason"] for d in _visit_rows(r, "front_side_ptz")] == ["followup"]


def test_vehicle_fold_does_not_grow_person_set(clock, knobs):
    """M1: a car on rear_ptz folds `vehicle_near`; a person on front_side_ptz
    3 s later still sends a person follow-up."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        clock.at(300)
        await r.mgr._async_handle_vehicle_trigger(V("rear_ptz"))
        clock.at(303)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        return r
    r = _run(body())
    assert [d["reason"] for d in _visit_rows(r, "rear_ptz")] == ["vehicle_near"]
    alerts = _alerts(r)
    assert len(alerts) == 2
    assert alerts[1]["title"] == PERSON_TITLE.format("Front Side PTZ")


def test_vehicle_followup_shares_camera_cap_with_person(clock, knobs):
    """A person follow-up on front_side_ptz uses that camera's slot: a car
    there next folds `followup_camera_used` (not counted)."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        clock.at(300)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        clock.at(320)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        return r
    r = _run(body())
    assert len(_alerts(r)) == 2
    assert [d["reason"] for d in _visit_rows(r, "front_side_ptz")] == [
        "followup", "followup_camera_used"]
    assert r.mgr.visit_stats()["visit_far_unalerted"] == 0


def test_vehicle_followup_no_visit_no_change(clock, knobs):
    async def body():
        r = await _setup()
        clock.at(0)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        return r
    r = _run(body())
    assert _calls(r) == []
    assert _visit_rows(r) == []
    assert r.mgr._last_vehicle_alert == {}


def test_vehicle_followup_pending_window_counted(clock, knobs):
    async def body():
        r = await _setup()
        gates, r.nm.async_notify = _gated_notify({1: None})
        clock.at(0)
        a = asyncio.create_task(r.mgr._async_handle_perimeter_trigger(P("g5_bullet")))
        await _spin()
        clock.at(3)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        gates[1].set()
        await a
        await _spin()
        return r
    r = _run(body())
    assert [d["reason"] for d in _visit_rows(r, "front_side_ptz")] == [
        "followup_pending_window"]
    assert r.mgr.visit_stats()["visit_far_unalerted"] == 1
    assert len(_alerts(r)) == 1
    assert len(_tripwires(r)) == 1


def test_vehicle_followup_vehicle_reach_zero_off(clock, knobs):
    """VEHICLE_REACH=0: car follow-ups off, person follow-ups unaffected."""
    knobs.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_VEHICLE_REACH", 0)

    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        clock.at(310)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        clock.at(320)
        await r.mgr._async_handle_perimeter_trigger(P("pool_equipment"))
        return r
    r = _run(body())
    assert [k["location"] for k in _alerts(r)] == [P("g5_bullet"), P("pool_equipment")]
    assert _visit_rows(r, "front_side_ptz") == []


def test_vehicle_followup_failed_dispatch_releases(clock, knobs):
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        r.nm.async_notify = AsyncMock(side_effect=[RuntimeError("down"), None])
        clock.at(310)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        released = (dict(r.mgr._visit["followup_cameras"]),
                    r.mgr._visit["followup_count"], set(r.mgr._vehicle_in_flight))
        clock.at(320)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        return r, released
    r, released = _run(body())
    assert released == ({}, 0, set())
    assert r.nm.async_notify.await_count == 2
    assert r.mgr.visit_stats()["visit_followups_vehicle"] == 1


# ---------------------------------------------------------------------------
# D3 / D4
# ---------------------------------------------------------------------------

def test_visit_gate_row_followup_inputs(clock, knobs):
    async def body():
        r = await _setup()
        boot = {k: r.mgr.gate_decision_stats()[k] for k in (
            "visit_followups_person", "visit_followups_vehicle",
            "visit_far_unalerted", "visit_followups_off_no_map")}
        await _open_visit(r, clock)
        clock.at(300)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        return r, boot
    r, boot = _run(body())
    assert boot == {"visit_followups_person": 0, "visit_followups_vehicle": 0,
                    "visit_far_unalerted": 0, "visit_followups_off_no_map": 0}
    row = _visit_rows(r, "front_side_ptz")[0]
    assert row["inputs"]["followup_kind"] == "person"
    assert row["inputs"]["followup_count"] == 1
    assert row["inputs"]["far_status"] == "far"
    assert row["inputs"]["cameras_seen"] == ["doorbell_lite", "g5_bullet"]


def test_visit_gate_row_cameras_seen_capped_at_16(clock, knobs):
    mgr = PerimeterAlertManager(_make_hass()[0])
    v = {"followup_count": 0, "cameras_seen": {f"c{i:02d}" for i in range(20)}}
    assert mgr._followup_inputs(v, "person", "far")["cameras_seen"] == [
        f"c{i:02d}" for i in range(16)]


def test_far_unalerted_tripwire_counts_only_losses(clock, knobs):
    """MAX=1 + two far cameras -> one MEDIUM; a second capped fold inside the
    window -> none; `followup_camera_used` never counts."""
    knobs.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT", 1)

    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        clock.at(300)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))  # sent
        clock.at(320)
        await r.mgr._async_handle_perimeter_trigger(P("pool_equipment"))  # cap
        clock.at(610)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))  # used
        clock.at(640)
        await r.mgr._async_handle_vehicle_trigger(V("utilities_ptz"))  # near
        clock.at(700)
        # pool_equipment joined the person set when its capped sighting
        # folded, so the second far camera is sonoffwindow (D0 node; its
        # neighbours front_door_aerial / utilities_ptz are not in the visit).
        await r.mgr._async_handle_perimeter_trigger(P("sonoffwindow"))  # cap again
        await _spin()
        return r
    r = _run(body())
    assert r.mgr.visit_stats()["visit_far_unalerted"] == 2
    assert len(_tripwires(r)) == 1
    reasons = [d["reason"] for d in _visit_rows(r)]
    assert reasons == ["followup", "followup_visit_cap", "followup_camera_used",
                       "vehicle_near", "followup_visit_cap"]


# ---------------------------------------------------------------------------
# Far-predicate outcomes not covered above
# ---------------------------------------------------------------------------

def test_visit_followup_same_camera_stays_folded(clock, knobs):
    """A camera already in the person set is `near` even though none of its
    neighbours is in the visit (g5_bullet again, after its cooldown)."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock, track=())
        clock.at(301)
        await r.mgr._async_handle_perimeter_trigger(P("g5_bullet"))
        return r
    r = _run(body())
    assert len(_alerts(r)) == 1
    assert [d["reason"] for d in _visit_rows(r, "g5_bullet")] == ["folded"]
    assert _visit_rows(r, "g5_bullet")[0]["inputs"]["far_status"] == "near"


def test_visit_followup_unmapped_camera_is_far(clock, knobs):
    """Operator: "treat as far". garage_a (not in the ring) at a house whose
    other cameras are mapped sends a follow-up."""
    async def body():
        r = await _setup(cameras=MADRONE + ["garage_a"])
        await _open_visit(r, clock)
        clock.at(120)
        await r.mgr._async_handle_perimeter_trigger(P("garage_a"))
        return r
    r = _run(body())
    assert len(_alerts(r)) == 2
    row = _visit_rows(r, "garage_a")[0]
    assert row["reason"] == "followup" and row["inputs"]["far_status"] == "far"


def test_vehicle_followup_in_hours_house_not_alerting(clock, knobs):
    """Inside vehicle hours but house_state not in the deep-night alert
    states (home_day): the deep-night path does not dispatch, so the car
    follow-up is considered there too (second call site). Severity is the
    visit's (HIGH at home_day)."""
    async def body():
        r = await _setup(house_state="home_day", hours=(0, 0))  # always in hours
        await _open_visit(r, clock)
        clock.at(310)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        await _spin()
        return r
    r = _run(body())
    alerts = _alerts(r)
    assert len(alerts) == 2
    assert alerts[1]["title"] == CAR_TITLE.format("Front Side PTZ")
    assert alerts[1]["severity"] == Severity.HIGH
    assert alerts[1]["hazard_type"] == "exterior_person"


# ---------------------------------------------------------------------------
# Fix-up round (reviews A / B / C)
# ---------------------------------------------------------------------------

def test_person_followup_extends_visit(clock, knobs):
    """C-H1: a sent person follow-up joins the visit: cameras_seen gains the
    camera, last_seen_at moves to it, and a sighting adjacent ONLY to it
    (madrone_g6_entry ~ front_side_ptz) then folds instead of alerting."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        clock.at(300)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        seen = set(r.mgr._visit["cameras_seen"])
        last = r.mgr._visit["last_seen_at"]
        clock.at(330)
        await r.mgr._async_handle_perimeter_trigger(P("madrone_g6_entry"))
        return r, seen, last
    r, seen, last = _run(body())
    assert seen == {"doorbell_lite", "g5_bullet", "front_side_ptz"}
    assert last == T0 + timedelta(seconds=300)
    assert len(_alerts(r)) == 2
    assert [d["reason"] for d in _visit_rows(r, "madrone_g6_entry")] == ["folded"]
    assert r.mgr.visit_stats()["visits_opened"] == 1


def test_person_followup_vlm_demoted_but_sent_keeps_slot(clock, knobs):
    """B-HIGH-1: VLM enforce demotes the follow-up below HIGH after it was
    reserved; it is still SENT, so it keeps its camera slot and the count,
    and its camera joins the visit. A later sighting there folds
    `followup_camera_used` (no second follow-up from that camera)."""
    async def _verdicts(*_a, **_k):
        return SimpleNamespace(description=None, person=None, location=None)

    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        knobs.setattr(_perimeter, "enrich_with_verdicts", _verdicts)
        r.mgr._vlm_gate_mode = lambda: _perimeter.PERIMETER_VLM_GATE_ENFORCE
        r.mgr._apply_vlm_gate = lambda *a, **k: Severity.MEDIUM
        clock.at(300)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        v = r.mgr._visit
        state = (dict(v["followup_cameras"]), v["followup_count"],
                 "front_side_ptz" in v["cameras_seen"])
        clock.at(610)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        return r, state
    r, state = _run(body())
    alerts = _alerts(r)
    assert alerts[1]["severity"] == Severity.MEDIUM
    assert state == ({"front_side_ptz": 1}, 1, True)
    assert len(alerts) == 2
    assert [d["reason"] for d in _visit_rows(r, "front_side_ptz")] == [
        "followup", "followup_camera_used"]
    assert r.mgr.visit_stats()["visit_followups_person"] == 1


def test_followup_in_flight_keeps_visit_open_near_gap(clock, knobs):
    """B-MED-3: last accepted sighting at 800 s; a far follow-up reserved at
    1690 s keeps the visit open, so a g5_bullet sighting at 1795 s (995 s
    after 800) folds into the same visit; the follow-up resolving at 2600 s
    (past any gap) opens no second visit."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock, track=())
        clock.at(800)
        await r.mgr._async_handle_perimeter_trigger(P("doorbell_lite"))  # fold
        gates, r.nm.async_notify = _gated_notify({1: None})
        clock.at(1690)
        a = asyncio.create_task(
            r.mgr._async_handle_perimeter_trigger(P("front_side_ptz")))
        await _spin()
        rec = r.mgr._visit
        clock.at(1795)
        await r.mgr._async_handle_perimeter_trigger(P("g5_bullet"))
        clock.at(2600)
        gates[1].set()
        await a
        return r, rec
    r, rec = _run(body())
    assert [d["reason"] for d in _visit_rows(r, "g5_bullet")] == ["folded"]
    assert r.mgr.visit_stats()["visits_opened"] == 1
    assert r.mgr._visit is rec
    assert "front_side_ptz" in rec["cameras_seen"]
    assert r.mgr.visit_stats()["visit_followups_person"] == 1


def test_vehicle_followup_per_camera_cooldown(clock, knobs):
    """C-H2: a car vehicle-alerted 10 s ago on that camera: no follow-up,
    no row."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        clock.at(310)
        r.mgr._last_vehicle_alert["front_side_ptz"] = clock.t - timedelta(seconds=10)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        return r
    r = _run(body())
    assert len(_alerts(r)) == 1
    assert _visit_rows(r, "front_side_ptz") == []


def test_vehicle_followup_track_already_alerted(clock, knobs):
    """C-H3: the owning car track already alerted (alert_count > 0): no
    follow-up, no row."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        clock.at(300)
        r.lk.observe("front_side_ptz", "car", None, 0.9, None, clock.t)
        r.lk.note_alert_dispatched("front_side_ptz", "car", clock.t)
        clock.at(310)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        return r
    r = _run(body())
    assert len(_alerts(r)) == 1
    assert _visit_rows(r, "front_side_ptz") == []


@pytest.mark.parametrize("nm_state", ["absent", "disabled"])
def test_vehicle_followup_nm_unavailable_releases_and_counts(clock, knobs, nm_state):
    """C-H4 / B-LOW-4: NM absent or disabled: the car follow-up never sends;
    reservation and in-flight key released, `followup_dispatch_failed`
    recorded and counted."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        if nm_state == "absent":
            r.hass.data[_const.DOMAIN].pop("notification_manager")
        else:
            r.nm.enabled = False
        clock.at(310)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        return r
    r = _run(body())
    v = r.mgr._visit
    assert (v["followup_cameras"], v["followup_count"], v["followup_inflight"]) == ({}, 0, set())
    assert r.mgr._vehicle_in_flight == set()
    assert [d["reason"] for d in _visit_rows(r, "front_side_ptz")] == [
        "followup", "followup_dispatch_failed"]
    assert r.mgr.visit_stats()["visit_far_unalerted"] == 1


def test_person_followup_nm_unavailable_releases_and_counts(clock, knobs):
    """B-LOW-4 (person): NM absent after the opener: the far person follow-up
    never sends; released, `followup_dispatch_failed`, counted."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        r.nm.enabled = False
        clock.at(300)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        return r
    r = _run(body())
    v = r.mgr._visit
    assert (v["followup_cameras"], v["followup_count"]) == ({}, 0)
    assert [d["reason"] for d in _visit_rows(r, "front_side_ptz")] == [
        "followup", "followup_dispatch_failed"]
    assert r.mgr.visit_stats()["visit_far_unalerted"] == 1


def test_vehicle_followup_notify_raises_releases_in_flight(clock, knobs):
    """C-H5: async_notify raises: reservation and in-flight released."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        r.nm.async_notify = AsyncMock(side_effect=RuntimeError("down"))
        clock.at(310)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        return r
    r = _run(body())
    assert r.mgr._visit["followup_count"] == 0
    assert r.mgr._visit["followup_inflight"] == set()
    assert r.mgr._vehicle_in_flight == set()


def _fire_scheduled(at):
    for _delay, cb in list(_nmr._scheduled):
        cb(at)
    _nmr._scheduled.clear()


def test_vehicle_followup_delayed_path_and_second_leg(clock, knobs):
    """Delayed car follow-up (snapshot offset > 0): one scheduled dispatch;
    a second NVR leg during the delay is blocked by the in-flight key the
    hand-off keeps; firing the timer sends once and keeps the reservation."""
    async def body():
        r = await _setup(snapshot_offset_s=5)
        _nmr._scheduled.clear()
        clock.at(0)
        await r.mgr._async_handle_perimeter_trigger(P("g5_bullet"))
        _fire_scheduled(clock.t)  # the opener is delayed too
        await _spin()
        assert r.mgr._visit is not None
        handles_before = len(r.mgr._pending_dispatches)
        clock.at(310)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        n_sched = len(_nmr._scheduled)
        handles_sched = len(r.mgr._pending_dispatches)
        inflight = set(r.mgr._vehicle_in_flight)
        clock.at(310.05)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz", "_2"))
        _fire_scheduled(clock.t)
        await _spin()
        return r, n_sched, inflight, handles_before, handles_sched
    r, n_sched, inflight, hb, hs = _run(body())
    assert hs == hb + 1 and len(r.mgr._pending_dispatches) == hb  # pruned
    assert n_sched == 1 and inflight == {"front_side_ptz"}
    alerts = _alerts(r)
    assert len(alerts) == 2 and alerts[1]["title"] == CAR_TITLE.format("Front Side PTZ")
    assert r.mgr._visit["followup_cameras"] == {"front_side_ptz": 1}
    assert r.mgr._vehicle_in_flight == set()


def test_vehicle_followup_dispatch_stopping_resolves_token(clock, knobs):
    """C-H6: HA stopping when the delayed car follow-up fires: nothing sent,
    the token resolves as failed (reservation released, in-flight cleared)."""
    async def body():
        r = await _setup(snapshot_offset_s=5)
        _nmr._scheduled.clear()
        clock.at(0)
        await r.mgr._async_handle_perimeter_trigger(P("g5_bullet"))
        _fire_scheduled(clock.t)  # the opener is delayed too
        await _spin()
        assert r.mgr._visit is not None
        clock.at(310)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        r.hass.is_stopping = True
        _fire_scheduled(clock.t)
        await _spin()
        return r
    r = _run(body())
    assert len(_alerts(r)) == 1
    v = r.mgr._visit
    assert (v["followup_cameras"], v["followup_count"], v["followup_inflight"]) == ({}, 0, set())
    assert r.mgr._vehicle_in_flight == set()


@pytest.mark.parametrize("mode", ["text", "raise"])
def test_vehicle_followup_enrichment(clock, knobs, mode):
    """Enrichment text is appended; an enrichment exception still sends."""
    async def _enrich(*_a, **_k):
        if mode == "raise":
            raise RuntimeError("llm down")
        return "A white SUV."

    async def body():
        r = await _setup()
        knobs.setattr(_perimeter, "enrich_dispatched_alert", _enrich)
        await _open_visit(r, clock)
        clock.at(310)
        await r.mgr._async_handle_vehicle_trigger(V("front_side_ptz"))
        return r
    r = _run(body())
    car = _alerts(r)[1]
    assert car["title"] == CAR_TITLE.format("Front Side PTZ")
    assert car["message"].endswith("\n\nA white SUV.") is (mode == "text")


def test_reserved_elsewhere_same_camera_not_counted(clock, knobs):
    """A-MED-2 / B-MED-2: a car follow-up on front_side_ptz is in flight; a
    person there is recorded `followup_reserved_elsewhere` but NOT counted
    (that camera is already being alerted)."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        gates, r.nm.async_notify = _gated_notify({1: None})
        clock.at(310)
        a = asyncio.create_task(r.mgr._async_handle_vehicle_trigger(V("front_side_ptz")))
        await _spin()
        clock.at(312)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        gates[1].set()
        await a
        await _spin()
        return r
    r = _run(body())
    assert [d["reason"] for d in _visit_rows(r, "front_side_ptz")] == [
        "followup", "followup_reserved_elsewhere"]
    assert r.mgr.visit_stats()["visit_far_unalerted"] == 0
    assert _tripwires(r) == []


def test_vehicle_pending_window_near_not_counted(clock, knobs):
    """A-MED-1: a car on rear_ptz (adjacent to the pending opener's
    g5_bullet) during the pending window records `vehicle_near`, uncounted."""
    async def body():
        r = await _setup()
        gates, r.nm.async_notify = _gated_notify({1: None})
        clock.at(0)
        a = asyncio.create_task(r.mgr._async_handle_perimeter_trigger(P("g5_bullet")))
        await _spin()
        clock.at(3)
        await r.mgr._async_handle_vehicle_trigger(V("rear_ptz"))
        gates[1].set()
        await a
        await _spin()
        return r
    r = _run(body())
    assert [d["reason"] for d in _visit_rows(r, "rear_ptz")] == ["vehicle_near"]
    assert r.mgr.visit_stats()["visit_far_unalerted"] == 0
    assert _tripwires(r) == []


def test_held_sighting_loss_counted(clock, knobs):
    """C: a far held sighting swallowed at resolve (the graph lookup raises)
    is recorded `followup_lookup_failed` and counted."""
    lk = _linker()
    real_in_graph = lk.in_graph
    state = {"broken": False}

    def _in_graph(cam):
        if state["broken"]:
            raise RuntimeError("graph gone")
        return real_in_graph(cam)
    lk.in_graph = _in_graph

    async def body():
        r = await _setup(linker=lk)
        gates, r.nm.async_notify = _gated_notify({1: None})
        clock.at(0)
        a = asyncio.create_task(r.mgr._async_handle_perimeter_trigger(P("g5_bullet")))
        await _spin()
        clock.at(5)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))  # held
        state["broken"] = True
        gates[1].set()
        await a
        await _spin()
        return r
    r = _run(body())
    assert [d["reason"] for d in _visit_rows(r, "front_side_ptz")] == [
        "held_pending", "followup_lookup_failed"]
    assert r.mgr.visit_stats()["visit_far_unalerted"] == 1


def test_held_followup_uses_held_time_and_severity(clock, knobs):
    """M2: the held follow-up is reserved with the HELD sighting's time and
    severity (visit last_seen = the held time, not the resolve time)."""
    async def body():
        r = await _setup()
        gates, r.nm.async_notify = _gated_notify({1: None})
        clock.at(0)
        a = asyncio.create_task(r.mgr._async_handle_perimeter_trigger(P("g5_bullet")))
        await _spin()
        clock.at(5)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))  # held
        tokens = []
        orig = r.mgr._visit_followup_reserve

        def _spy(*a, **k):
            tok = orig(*a, **k)
            tokens.append(tok)
            return tok
        r.mgr._visit_followup_reserve = _spy
        clock.at(60)
        gates[1].set()
        await a
        await _spin(40)
        return r, tokens
    r, tokens = _run(body())
    assert len(tokens) == 1
    assert tokens[0]["at"] == T0 + timedelta(seconds=5)
    assert tokens[0]["severity"] == Severity.CRITICAL
    assert r.mgr._visit["last_seen_at"] == T0 + timedelta(seconds=5)
    assert r.mgr.visit_stats()["visit_followups_person"] == 1


def test_held_followup_teardown_and_spawn_failure_release(clock, knobs):
    """M2 releases: manager stopping -> no reservation, loss counted;
    transfer cannot be scheduled -> reservation released, loss counted."""
    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        v = r.mgr._visit
        held = {"entity_id": P("front_side_ptz"), "at": clock.t,
                "severity": Severity.CRITICAL, "camera": "front_side_ptz",
                "egress_realert": False}
        r.mgr._active = False
        stopped = r.mgr._visit_held_followup(v, held)
        r.mgr._active = True

        def _boom(coro, *a, **k):
            coro.close()
            raise RuntimeError("no loop")
        r.hass.async_create_task = _boom
        failed = r.mgr._visit_held_followup(v, held)
        return r, stopped, failed
    r, stopped, failed = _run(body())
    assert stopped is False and failed is False
    v = r.mgr._visit
    assert (v["followup_cameras"], v["followup_count"], v["followup_inflight"]) == ({}, 0, set())
    assert [d["reason"] for d in _visit_rows(r, "front_side_ptz")] == [
        "followup_dispatch_failed", "followup", "followup_dispatch_failed"]
    assert r.mgr.visit_stats()["visit_far_unalerted"] == 2


def test_far_unalerted_tripwire_renotify_zero_disables(clock, knobs):
    knobs.setattr(_perimeter, "PERIMETER_VISIT_FAR_UNALERTED_RENOTIFY_S", 0)
    knobs.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT", 1)

    async def body():
        r = await _setup()
        await _open_visit(r, clock)
        clock.at(300)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))
        clock.at(320)
        await r.mgr._async_handle_perimeter_trigger(P("pool_equipment"))  # cap
        await _spin()
        return r
    r = _run(body())
    assert r.mgr.visit_stats()["visit_far_unalerted"] == 1
    assert _tripwires(r) == []
    assert r.mgr._far_unalerted_last is None


def test_far_unalerted_tripwire_nm_none_guard(clock, knobs):
    async def body():
        r = await _setup()
        r.hass.data[_const.DOMAIN].pop("notification_manager")
        r.mgr._note_far_unalerted("followup_visit_cap", "pool_equipment", clock.t)
        await _spin()
        return r
    r = _run(body())
    assert r.mgr.visit_stats()["visit_far_unalerted"] == 1
    assert r.mgr._far_unalerted_last == T0
    assert r.nm.async_notify.await_count == 0


def test_shipped_const_defaults():
    """The UNPATCHED const.py defaults (no monkeypatch in this test)."""
    c = _const
    assert c.PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT == 2
    assert c.PERIMETER_VISIT_FOLLOWUP_PER_CAMERA == 1
    assert c.PERIMETER_VISIT_FOLLOWUP_PERSON_REACH == 2
    assert c.PERIMETER_VISIT_FOLLOWUP_VEHICLE_REACH == 2
    assert c.PERIMETER_VISIT_FAR_UNALERTED_RENOTIFY_S == 86400
    # perimeter_alert imported the same values (not shadowed).
    assert _perimeter.PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT == 2


def test_held_followup_sent_higher_raises_visit(clock, knobs):
    """M2: HIGH opener (home_day) in flight, far sighting held; the house
    goes away before the held follow-up runs, so it is sent CRITICAL and the
    visit's max severity rises to CRITICAL (a later CRITICAL then folds)."""
    async def body():
        r = await _setup(house_state="home_day")
        gates, r.nm.async_notify = _gated_notify({1: None})
        clock.at(0)
        a = asyncio.create_task(r.mgr._async_handle_perimeter_trigger(P("g5_bullet")))
        await _spin()
        clock.at(5)
        await r.mgr._async_handle_perimeter_trigger(P("front_side_ptz"))  # held
        r.hass.data[_const.DOMAIN]["coordinator_manager"].house_state = "away"
        gates[1].set()
        await a
        await _spin(40)
        return r
    r = _run(body())
    sev = [k["severity"] for k in _alerts(r)]
    assert sev == [Severity.HIGH, Severity.CRITICAL]
    assert r.mgr._visit["max_severity_sent"] == Severity.CRITICAL
