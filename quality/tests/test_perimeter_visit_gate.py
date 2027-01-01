"""PERIMETER-ALERT-STORM-AWAY-1 D1 + D6: one alert per visit, storm trip-wire.

Plan: docs/planning/PLANNING_perimeter_alert_storm_and_routing.md §5 D1/D6.
Bug classes guarded: #53 (gate computed but not consumed at the dispatch
site), #62 (no source greps: every test drives the real
`_async_handle_perimeter_trigger` on a real `PerimeterAlertManager`), #63
(boundaries use literals 899/900/3599/3600, never the imported constants).

Oracles are hand-derived from the plan's rules, not from re-running code:
  * a visit opens on the first >= HIGH dispatch;
  * a sighting at <= the visit's highest dispatched severity folds while
    (now - last accepted sighting) < 900 s and visit age < 3600 s;
  * a strictly higher severity breaks through ("Person Escalated").
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from test_perimeter_alert_nm_routing import (  # noqa: E402
    PerimeterAlertManager,
    Severity,
    _const,
    _make_hass,
    _perimeter,
)

CAMS = [
    "camera.cam_a", "camera.cam_b", "camera.cam_c", "camera.cam_d",
    "camera.cam_e", "camera.cam_f", "camera.cam_g", "camera.cam_h",
]
T0 = datetime(2026, 12, 21, 15, 46, 0, tzinfo=timezone.utc)
ESCALATED_TITLE = "Perimeter Alert — Person Escalated"


def _sensor(letter: str) -> str:
    return f"binary_sensor.cam_{letter}_person_occupancy"


class _Clock:
    def __init__(self) -> None:
        self.t = T0

    def now(self) -> datetime:
        return self.t

    def utcnow(self) -> datetime:
        return self.t

    def at(self, seconds: float) -> None:
        self.t = T0 + timedelta(seconds=seconds)


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(
        _perimeter, "dt_util",
        SimpleNamespace(now=c.now, utcnow=c.utcnow),
    )
    return c


@pytest.fixture
def knobs(monkeypatch):
    """Pin the shipped defaults as literals (a test that imported the
    constants would move with a mutation of them)."""
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_GAP_S", 900)
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_MAX_S", 3600)
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_MIN_SEVERITY", "HIGH")
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_STORM_ALARM", 6)
    # PERIMETER-VISIT-SWALLOWS-NEW-ARRIVAL-1: these tests pin the visit gate
    # WITHOUT follow-ups (their rigs have no linker, which the follow-up
    # far-check would count as `lookup_failed`). MAX_PER_VISIT = 0 is the
    # follow-up kill switch, so every test here doubles as byte-identity
    # evidence for it. Follow-up behaviour: test_perimeter_visit_followup.py.
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT", 0)
    return monkeypatch


def _rig(house_state="away"):
    hass, nm = _make_hass(house_state=house_state, perimeter_cameras=list(CAMS))
    return hass, nm


async def _setup(hass) -> PerimeterAlertManager:
    mgr = PerimeterAlertManager(hass)
    await mgr.async_setup()
    # Real task scheduling for the pending-transfer and the storm notify.
    hass.async_create_task = (
        lambda coro, *a, **k: asyncio.get_running_loop().create_task(coro)
    )
    return mgr


def _locations(nm) -> list[str]:
    return [c.kwargs["location"] for c in nm.async_notify.await_args_list]


def _set_state(hass, state: str) -> None:
    hass.data[_const.DOMAIN]["coordinator_manager"].house_state = state


# ---------------------------------------------------------------------------
# D1
# ---------------------------------------------------------------------------

def test_cross_camera_folds(clock, knobs):
    """Away, A/B/C at 0, 2, 6 min, all CRITICAL -> one alert (today: 3)."""
    async def body():
        hass, nm = _rig("away")
        mgr = await _setup(hass)
        for t, cam in ((0, "a"), (120, "b"), (360, "c")):
            clock.at(t)
            await mgr._async_handle_perimeter_trigger(_sensor(cam))
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor("a")]
    assert nm.async_notify.await_args.kwargs["severity"] == Severity.CRITICAL
    stats = mgr.visit_stats()
    assert stats["visits_opened"] == 1
    assert stats["sightings_folded"] == 2
    assert stats["visit_open"]["cameras_seen"] == ["cam_a", "cam_b", "cam_c"]
    # Diagnostic sensor surface (exterior open-tracks sensor reads this).
    diag = mgr.gate_decision_stats()
    assert diag["visits_opened"] == 1 and diag["sightings_folded"] == 2
    assert diag["visit_breakthroughs"] == 0 and "storm_tripwire_last" in diag
    row = mgr._last_gate_decisions["cam_c"]["visit"]
    assert row["suppressed"] is True and row["reason"] == "folded"
    assert row["inputs"]["visit_opened_at"] == T0.isoformat()


def test_severity_raise_breaks_through(clock, knobs):
    """Visit open at HIGH (home); house flips to away; next CRITICAL is
    dispatched as "Person Escalated"; a CRITICAL 1 min later folds."""
    async def body():
        hass, nm = _rig("home_day")
        mgr = await _setup(hass)
        clock.at(0)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        _set_state(hass, "away")
        clock.at(60)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))
        clock.at(120)
        await mgr._async_handle_perimeter_trigger(_sensor("c"))
        return mgr, nm
    mgr, nm = asyncio.run(body())
    calls = nm.async_notify.await_args_list
    assert [c.kwargs["severity"] for c in calls] == [Severity.HIGH, Severity.CRITICAL]
    assert calls[1].kwargs["title"] == ESCALATED_TITLE
    assert calls[1].kwargs["location"] == _sensor("b")
    stats = mgr.visit_stats()
    assert stats["visit_breakthroughs"] == 1
    assert stats["visits_opened"] == 1
    assert stats["visit_open"]["max_severity_sent"] == "CRITICAL"
    assert stats["sightings_folded"] == 1


def test_gap_reopens(clock, knobs):
    """899 s after the last accepted sighting still folds (and extends);
    900 s after it opens a new visit."""
    async def body():
        hass, nm = _rig("away")
        mgr = await _setup(hass)
        for t, cam in ((0, "a"), (899, "b"), (1798, "c"), (2698, "d")):
            clock.at(t)
            await mgr._async_handle_perimeter_trigger(_sensor(cam))
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor("a"), _sensor("d")]
    assert mgr.visit_stats()["visits_opened"] == 2


def test_max_age_reopens(clock, knobs):
    """A continuous visit (sightings every 10 min) folds up to 3599 s of
    age; the sighting at 3600 s opens a new visit."""
    seq = [(0, "a"), (600, "b"), (1200, "c"), (1800, "d"), (2400, "e"),
           (3000, "f"), (3599, "g"), (3600, "h")]

    async def body():
        hass, nm = _rig("away")
        mgr = await _setup(hass)
        for t, cam in seq:
            clock.at(t)
            await mgr._async_handle_perimeter_trigger(_sensor(cam))
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor("a"), _sensor("h")]


def test_kill_switch_byte_identical(clock, knobs):
    """PERIMETER_VISIT_GAP_S = 0 -> today's dispatch list exactly: the
    per-camera 300 s cooldown is the only limit (hand-derived oracle)."""
    knobs.setattr(_perimeter, "PERIMETER_VISIT_GAP_S", 0)
    seq = [(0, "a"), (10, "b"), (120, "a"), (299, "b"), (300, "a"),
           (420, "c"), (611, "b"), (700, "a")]
    # Oracle: a@0 sent; b@10 sent; a@120 cooldown; b@299 cooldown (289 s);
    # a@300 sent (300 s); c@420 sent; b@611 sent (601 s); a@700 sent
    # (400 s after a@300).
    expected = [_sensor(c) for c in ("a", "b", "a", "c", "b", "a")]

    async def body():
        hass, nm = _rig("away")
        mgr = await _setup(hass)
        for t, cam in seq:
            clock.at(t)
            await mgr._async_handle_perimeter_trigger(_sensor(cam))
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == expected
    assert all(c.kwargs["title"] != ESCALATED_TITLE
               for c in nm.async_notify.await_args_list)
    stats = mgr.visit_stats()
    assert stats["visits_opened"] == 0 and stats["sightings_folded"] == 0
    assert mgr._visit is None and mgr._visit_pending is None
    assert not any("visit" in g for g in mgr._last_gate_decisions.values())


def test_failed_dispatch_does_not_open_visit(clock, knobs):
    async def body():
        hass, nm = _rig("away")
        nm.async_notify = AsyncMock(side_effect=[RuntimeError("nm down"), None])
        mgr = await _setup(hass)
        clock.at(0)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        assert mgr._visit is None and mgr._visit_pending is None
        clock.at(60)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor("a"), _sensor("b")]
    assert mgr.visit_stats()["visits_opened"] == 1


def _blocking_notify(results):
    """async_notify whose FIRST call waits on a gate, then yields
    results[0] (an exception instance -> raised)."""
    gate = asyncio.Event()
    calls = {"n": 0}

    async def _notify(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            await gate.wait()
            r = results[0]
            if isinstance(r, BaseException):
                raise r
    return gate, AsyncMock(side_effect=_notify)


def test_pending_visit_failed_dispatch_releases_to_sibling(clock, knobs):
    """A's opening dispatch fails while B and C were held during it: C (the
    newest held) is dispatched, B is counted folded. A "fold into pending"
    design with no transfer would send nothing."""
    async def body():
        hass, nm = _rig("away")
        gate, nm.async_notify = _blocking_notify([RuntimeError("nm down")])
        mgr = await _setup(hass)
        clock.at(0)
        a = asyncio.create_task(mgr._async_handle_perimeter_trigger(_sensor("a")))
        for _ in range(5):
            await asyncio.sleep(0)
        assert mgr._visit_pending is not None
        clock.at(20)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))
        clock.at(40)
        await mgr._async_handle_perimeter_trigger(_sensor("c"))
        assert nm.async_notify.await_count == 1
        gate.set()
        await a
        for _ in range(20):
            await asyncio.sleep(0)
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor("a"), _sensor("c")]
    stats = mgr.visit_stats()
    assert stats["visit_pending_transfers"] == 1
    assert stats["visits_opened"] == 1
    assert stats["sightings_folded"] == 1
    assert stats["visit_open"]["first_camera"] == "cam_c"
    assert mgr._dispatch_in_flight == set()


def test_pending_visit_holds_concurrent_sighting(clock, knobs):
    """B arrives while A's opening dispatch is in flight: B is held, then
    folded into the visit A opens -> one alert."""
    async def body():
        hass, nm = _rig("away")
        gate, nm.async_notify = _blocking_notify([None])
        mgr = await _setup(hass)
        clock.at(0)
        a = asyncio.create_task(mgr._async_handle_perimeter_trigger(_sensor("a")))
        for _ in range(5):
            await asyncio.sleep(0)
        clock.at(30)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))
        assert mgr._last_gate_decisions["cam_b"]["visit"]["reason"] == "held_pending"
        gate.set()
        await a
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor("a")]
    v = mgr.visit_stats()["visit_open"]
    assert v["cameras_seen"] == ["cam_a", "cam_b"]
    assert v["folded_count"] == 1
    assert v["last_seen_at"] == (T0 + timedelta(seconds=30)).isoformat()


def test_fold_does_not_stamp_cooldown_or_burst(clock, knobs):
    async def body():
        hass, nm = _rig("away")
        mgr = await _setup(hass)
        clock.at(0)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        clock.at(100)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))
        assert "cam_b" not in mgr._last_alert
        assert "cam_b" not in mgr._recent_alerts_by_camera
        assert "cam_a" in mgr._last_alert
        # Behavioural proof: with the visit gate off, b fires again at
        # 200 s (100 s after its fold). Had the fold stamped b's 300 s
        # cooldown, this edge would be dropped.
        knobs.setattr(_perimeter, "PERIMETER_VISIT_GAP_S", 0)
        clock.at(200)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor("a"), _sensor("b")]


def test_exemption_same_severity_folds(clock, knobs, monkeypatch):
    """Inside a visit a classification-transition exemption that does NOT
    raise severity folds (the 48 measured "Person Escalated" rows), and its
    optimistic seed is rolled back."""
    async def body():
        hass, nm = _rig("away")
        mgr = await _setup(hass)
        clock.at(0)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        granted = []
        rolled = []
        monkeypatch.setattr(
            mgr, "_classification_transition_exemption_permitted",
            lambda **kw: granted.append(kw["cooldown_key"]) or "circling",
        )
        monkeypatch.setattr(
            mgr, "_rollback_transition_exemption",
            lambda **kw: rolled.append((kw["cooldown_key"], kw["cls"])),
        )
        clock.at(60)  # inside a's cooldown -> exemption offered and granted
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        return mgr, nm, granted, rolled
    mgr, nm, granted, rolled = asyncio.run(body())
    assert granted == ["cam_a"]
    assert _locations(nm) == [_sensor("a")]
    assert ("cam_a", "circling") in rolled
    assert mgr._last_gate_decisions["cam_a"]["visit"]["reason"] == "folded"


def test_cooldown_dropped_edge_does_not_extend_visit(clock, knobs):
    """An edge dropped by the per-camera cooldown returns before the visit
    gate (LOW-5): it does not extend last_seen_at, so a sighting 901 s after
    the opening alert starts a new visit. Had the cooldown edge at 200 s
    extended the visit, the 901 s sighting would fold."""
    async def body():
        hass, nm = _rig("away")
        mgr = await _setup(hass)
        clock.at(0)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        clock.at(200)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        clock.at(901)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor("a"), _sensor("b")]
    assert mgr._last_suppression["cam_a"]["reason"] == "cooldown"


def test_below_min_severity_is_not_gated(clock, knobs):
    """MEDIUM alerts are not gated and do not extend a visit: with a
    CRITICAL visit open (away), a MEDIUM sighting (guest) still dispatches
    and leaves last_seen_at untouched; MEDIUM alone never opens a visit."""
    async def body():
        hass, nm = _rig("away")
        mgr = await _setup(hass)
        clock.at(0)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        _set_state(hass, "guest")
        clock.at(60)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))
        clock.at(120)
        await mgr._async_handle_perimeter_trigger(_sensor("c"))
        return mgr, nm
    mgr, nm = asyncio.run(body())
    calls = nm.async_notify.await_args_list
    assert [c.kwargs["severity"] for c in calls] == [
        Severity.CRITICAL, Severity.MEDIUM, Severity.MEDIUM,
    ]
    v = mgr.visit_stats()["visit_open"]
    assert v["last_seen_at"] == T0.isoformat()
    assert v["cameras_seen"] == ["cam_a"]


# ---------------------------------------------------------------------------
# D6
# ---------------------------------------------------------------------------

def _storm_calls(nm):
    return [c for c in nm.async_notify.await_args_list
            if c.kwargs.get("severity") == Severity.MEDIUM
            and c.kwargs.get("hazard_type") is None]


def test_storm_tripwire_fires_once(clock, knobs):
    """7 >= HIGH dispatches inside 60 min with alarm 6 -> exactly one MEDIUM
    notify (hazard None); the 8th does not re-notify within 24 h."""
    knobs.setattr(_perimeter, "PERIMETER_VISIT_GAP_S", 0)  # let all 8 dispatch

    async def body():
        hass, nm = _rig("away")
        mgr = await _setup(hass)
        for i, cam in enumerate("abcdefgh"):
            clock.at(i * 60)
            await mgr._async_handle_perimeter_trigger(_sensor(cam))
            for _ in range(5):
                await asyncio.sleep(0)
            if i == 5:
                assert _storm_calls(nm) == []  # 6 is not > 6
        return mgr, nm
    mgr, nm = asyncio.run(body())
    storm = _storm_calls(nm)
    assert len(storm) == 1
    assert "7 alerts in 1 h" in storm[0].kwargs["message"]
    assert mgr.visit_stats()["storm_tripwire_last"] == (
        T0 + timedelta(seconds=360)
    ).isoformat()


def test_storm_tripwire_disabled_at_zero(clock, knobs):
    knobs.setattr(_perimeter, "PERIMETER_VISIT_GAP_S", 0)
    knobs.setattr(_perimeter, "PERIMETER_VISIT_STORM_ALARM", 0)

    async def body():
        hass, nm = _rig("away")
        mgr = await _setup(hass)
        for i, cam in enumerate("abcdefgh"):
            clock.at(i * 60)
            await mgr._async_handle_perimeter_trigger(_sensor(cam))
            for _ in range(5):
                await asyncio.sleep(0)
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert len(nm.async_notify.await_args_list) == 8
    assert _storm_calls(nm) == []
    assert mgr.visit_stats()["storm_tripwire_last"] is None
