"""PERIMETER-ALERT-STORM-AWAY-1 fix-up: review A-MED / A-LOW / B-LOW-1 and the
Review C untested sites (visit reservation lifecycle, delayed dispatch,
transfer guards, storm filters, teardown).

Drives the real `PerimeterAlertManager`; reservation-guard tests call the
real `_visit_resolve` / `_visit_gate_decide` with hand-built held sightings
(the only practical way to reach each guard independently).
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

import test_perimeter_alert_nm_routing as _nmr
from test_perimeter_alert_nm_routing import (  # noqa: E402
    PerimeterAlertManager,
    Severity,
    _make_hass,
    _perimeter,
)
from test_perimeter_visit_gate import (  # noqa: E402
    CAMS, T0, _locations, _sensor, _set_state, _setup,
    clock, knobs,  # noqa: F401  (fixtures)
)


def _gated_notify(block: dict[int, object]):
    """async_notify whose Nth call (1-based) waits on its own Event, then
    raises if the mapped value is an exception."""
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


async def _spin(n=10):
    for _ in range(n):
        await asyncio.sleep(0)


# --- Review A-MED ------------------------------------------------------------

def test_concurrent_raises_one_breakthrough(clock, knobs):
    """Open HIGH visit; two CRITICAL raises arrive while the first raise's
    send is in flight -> exactly one break-through dispatch."""
    async def body():
        hass, nm = _make_hass(house_state="home_day", perimeter_cameras=list(CAMS))
        gates, nm.async_notify = _gated_notify({2: None})
        mgr = await _setup(hass)
        clock.at(0)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        _set_state(hass, "away")
        clock.at(30)
        b = asyncio.create_task(mgr._async_handle_perimeter_trigger(_sensor("b")))
        await _spin()
        clock.at(31)
        await mgr._async_handle_perimeter_trigger(_sensor("c"))
        gates[2].set()
        await b
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor("a"), _sensor("b")]
    assert mgr.visit_stats()["visit_breakthroughs"] == 1
    assert mgr._visit.get("raise_in_flight") is None


def test_failed_raise_is_dropped(clock, knobs):
    """A raise whose send fails no longer blocks the next raise."""
    async def body():
        hass, nm = _make_hass(house_state="home_day", perimeter_cameras=list(CAMS))
        nm.async_notify = AsyncMock(side_effect=[None, RuntimeError("x"), None])
        mgr = await _setup(hass)
        clock.at(0)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        _set_state(hass, "away")
        clock.at(30)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))
        clock.at(60)
        await mgr._async_handle_perimeter_trigger(_sensor("c"))
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor(x) for x in "abc"]
    assert mgr._visit["max_severity_sent"] == Severity.CRITICAL


# --- D5 + Review A-LOW: break-through during a pending opener ---------------

def test_pending_breakthrough_and_opened_at_min(clock, knobs):
    """HIGH opener in flight; CRITICAL arrives -> dispatched at once (D5) and
    opens the visit; when the opener lands, opened_at moves back to it."""
    async def body():
        hass, nm = _make_hass(house_state="home_day", perimeter_cameras=list(CAMS))
        gates, nm.async_notify = _gated_notify({1: None})
        mgr = await _setup(hass)
        clock.at(0)
        a = asyncio.create_task(mgr._async_handle_perimeter_trigger(_sensor("a")))
        await _spin()
        _set_state(hass, "away")
        clock.at(10)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))
        assert mgr._visit["opened_at"] == T0 + timedelta(seconds=10)
        gates[1].set()
        await a
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert [c.kwargs["severity"] for c in nm.async_notify.await_args_list] == [
        Severity.HIGH, Severity.CRITICAL]
    assert mgr._visit["opened_at"] == T0
    assert mgr._visit["max_severity_sent"] == Severity.CRITICAL


# --- Review B-LOW-1 ----------------------------------------------------------

def test_failed_opener_held_folds_into_breakthrough_visit(clock, knobs):
    async def body():
        hass, nm = _make_hass(house_state="home_day", perimeter_cameras=list(CAMS))
        gates, nm.async_notify = _gated_notify({1: RuntimeError("down")})
        mgr = await _setup(hass)
        clock.at(0)
        a = asyncio.create_task(mgr._async_handle_perimeter_trigger(_sensor("a")))
        await _spin()
        _set_state(hass, "away")
        clock.at(10)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))  # breakthrough
        _set_state(hass, "home_day")
        clock.at(20)
        await mgr._async_handle_perimeter_trigger(_sensor("c"))  # held (HIGH)
        assert mgr._visit_pending["held"]["camera"] == "cam_c"
        gates[1].set()
        await a
        await _spin(20)
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor("a"), _sensor("b")]
    st = mgr.visit_stats()
    assert st["visit_pending_transfers"] == 0
    assert "cam_c" in st["visit_open"]["cameras_seen"]


# --- 1: early exit after the token is reserved; pending-age backstop --------

def test_early_exit_clears_pending_and_next_alerts(clock, knobs):
    async def body():
        hass, nm = _make_hass(house_state="away", perimeter_cameras=list(CAMS))
        mgr = await _setup(hass)
        nm.enabled = False  # NM-absent return inside finish
        clock.at(0)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        assert mgr._visit_pending is None
        nm.enabled = True
        clock.at(10)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor("b")]


def test_pending_age_backstop(clock, knobs):
    async def body():
        hass, nm = _make_hass(house_state="away", perimeter_cameras=list(CAMS))
        mgr = await _setup(hass)
        mgr._visit_pending = mgr._visit_token("open", Severity.CRITICAL, T0, "x")
        clock.at(899)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        assert nm.async_notify.await_count == 0
        clock.at(900)
        await mgr._async_handle_perimeter_trigger(_sensor("b"))
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert _locations(nm) == [_sensor("b")]


# --- 2: delayed dispatch (delay_s > 0) ---------------------------------------

def _delayed_rig():
    hass, nm = _make_hass(house_state="away", perimeter_cameras=list(CAMS),
                          snapshot_offset_s=5)
    _nmr._scheduled.clear()
    return hass, nm


def test_delayed_dispatch_hands_off_key_and_token(clock, knobs):
    async def body():
        hass, nm = _delayed_rig()
        mgr = await _setup(hass)
        clock.at(0)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        tok = mgr._visit_pending
        assert tok is not None and tok["handed_off"] is True
        assert tok["resolved"] is False
        assert "cam_a" in mgr._dispatch_in_flight
        assert nm.async_notify.await_count == 0
        delay, cb = _nmr._scheduled[-1]
        assert delay == 5
        cb(None)
        await _spin()
        return mgr, nm, tok
    mgr, nm, tok = asyncio.run(body())
    assert nm.async_notify.await_count == 1
    assert tok["resolved"] is True
    assert mgr._dispatch_in_flight == set()
    assert mgr.visit_stats()["visits_opened"] == 1


def test_teardown_before_timer_resolves_token(clock, knobs):
    async def body():
        hass, nm = _delayed_rig()
        mgr = await _setup(hass)
        clock.at(0)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        tok = mgr._visit_pending
        mgr._active = False  # teardown latch reached before the timer
        _, cb = _nmr._scheduled[-1]
        cb(None)
        await _spin()
        return mgr, nm, tok
    mgr, nm, tok = asyncio.run(body())
    assert nm.async_notify.await_count == 0
    assert tok["resolved"] is True
    assert mgr._visit_pending is None
    assert mgr._dispatch_in_flight == set()


# --- 3: transfer wrapper + guards -------------------------------------------

def test_transfer_wrapper_resolves_on_early_exit(clock, knobs):
    async def body():
        hass, nm = _make_hass(house_state="away", perimeter_cameras=list(CAMS))
        mgr = await _setup(hass)
        clock.at(0)
        tok = mgr._visit_token("open", Severity.CRITICAL, T0, "cam_a")
        mgr._visit_pending = tok
        mgr._last_alert["cam_a"] = T0  # cooldown -> returns before reserve
        await mgr._async_handle_perimeter_trigger(_sensor("a"), visit_transfer=tok)
        return mgr, nm, tok
    mgr, nm, tok = asyncio.run(body())
    assert nm.async_notify.await_count == 0
    assert tok["resolved"] is True
    assert mgr._visit_pending is None


def _held(at, egress=False, sev=Severity.CRITICAL, cam="cam_b"):
    return {"entity_id": _sensor(cam[-1]), "at": at, "severity": sev,
            "camera": cam, "egress_realert": egress}


def _guard_rig():
    hass, nm = _make_hass(house_state="away", perimeter_cameras=list(CAMS))
    mgr = asyncio.run(_setup_sync(hass))
    calls = []

    async def _spy(entity_id, egress_realert=False, visit_transfer=None):
        calls.append((entity_id, egress_realert, visit_transfer))
    mgr._async_handle_perimeter_trigger = _spy
    return hass, mgr, calls


async def _setup_sync(hass):
    mgr = PerimeterAlertManager(hass)
    await mgr.async_setup()
    return mgr


def _open_tok(mgr, held):
    tok = mgr._visit_token("open", Severity.CRITICAL, T0, "cam_a")
    tok["held"] = held
    mgr._visit_pending = tok
    return tok


def test_transfer_carries_held_identity(clock, knobs):
    hass, mgr, calls = _guard_rig()
    tasks = []
    hass.async_create_task = lambda coro: tasks.append(coro) or _Done()
    clock.at(30)
    tok = _open_tok(mgr, _held(T0 + timedelta(seconds=20), egress=True,
                               sev=Severity.HIGH, cam="cam_c"))
    mgr._visit_resolve(tok, ok=False, severity=None)
    asyncio.run(tasks[0])
    eid, egress, new_tok = calls[0]
    assert eid == _sensor("c") and egress is True
    assert new_tok is mgr._visit_pending
    assert new_tok["severity"] == Severity.HIGH and new_tok["camera"] == "cam_c"
    # decide() with the transfer token re-stamps the resolved severity/camera
    d = mgr._visit_gate_decide("cam_c", _sensor("c"), clock.now(),
                               Severity.CRITICAL, transfer=new_tok)
    assert d["action"] == "open" and d["token"] is new_tok
    assert new_tok["severity"] == Severity.CRITICAL


class _Done:
    def add_done_callback(self, _cb):
        pass


@pytest.mark.parametrize("guard", ["inactive", "stale", "other_pending", "no_schedule"])
def test_transfer_guards(clock, knobs, guard):
    hass, mgr, calls = _guard_rig()
    tasks = []
    hass.async_create_task = lambda coro: tasks.append(coro) or _Done()
    clock.at(100)
    held_at = T0 + timedelta(seconds=90)
    if guard == "stale":
        clock.at(990)  # 900 s after the held sighting
    tok = _open_tok(mgr, _held(held_at))
    other = None
    if guard == "inactive":
        mgr._active = False
    elif guard == "other_pending":
        other = mgr._visit_token("open", Severity.CRITICAL, T0, "cam_z")
    elif guard == "no_schedule":
        def _boom(coro):
            coro.close()
            raise RuntimeError("no loop")
        hass.async_create_task = _boom
    if other is not None:
        # resolve sees a DIFFERENT live reservation
        mgr._visit_pending = other
    mgr._visit_resolve(tok, ok=False, severity=None)
    for c in tasks:
        c.close()
    assert calls == []
    assert tasks == []
    if guard == "other_pending":
        assert mgr._visit_pending is other
        assert other["held"]["camera"] == "cam_b"
    else:
        assert mgr._visit_pending is None
    if guard == "no_schedule":
        assert mgr.visit_stats()["visit_pending_transfers"] == 1


# --- 4: resolve semantics -----------------------------------------------------

def test_post_vlm_demotion_does_not_open_visit(clock, knobs):
    hass, mgr, _ = _guard_rig()
    tok = _open_tok(mgr, None)
    mgr._visit_resolve(tok, ok=True, severity=Severity.LOW)
    assert mgr._visit is None
    assert mgr.visit_stats()["visits_opened"] == 0


def test_double_resolve_is_noop(clock, knobs):
    hass, mgr, calls = _guard_rig()
    tasks = []
    hass.async_create_task = lambda coro: tasks.append(coro) or _Done()
    clock.at(30)
    tok = _open_tok(mgr, _held(T0 + timedelta(seconds=20)))
    mgr._visit_resolve(tok, ok=False, severity=None)
    mgr._visit_pending = None
    tok["held"] = _held(T0 + timedelta(seconds=25))
    mgr._visit_resolve(tok, ok=False, severity=None)
    for c in tasks:
        c.close()
    assert len(tasks) == 1
    assert mgr.visit_stats()["visit_pending_transfers"] == 1


def test_accept_extends_last_seen(clock, knobs):
    hass, mgr, _ = _guard_rig()
    clock.at(100)
    mgr._visit_accept(T0, Severity.HIGH, "cam_a")
    mgr._visit_accept(T0 + timedelta(seconds=100), Severity.HIGH, "cam_b")
    assert mgr._visit["last_seen_at"] == T0 + timedelta(seconds=100)
    assert mgr._visit["opened_at"] == T0
    assert mgr.visit_stats()["visits_opened"] == 1


# --- 5: storm filters, teardown ---------------------------------------------

def _storm(nm):
    return [c for c in nm.async_notify.await_args_list
            if c.kwargs.get("severity") == Severity.MEDIUM
            and c.kwargs.get("hazard_type") is None]


@pytest.mark.parametrize("case", ["below_min", "outside_window"])
def test_storm_filters(clock, knobs, case):
    knobs.setattr(_perimeter, "PERIMETER_VISIT_GAP_S", 0)

    async def body():
        state = "guest" if case == "below_min" else "away"
        hass, nm = _make_hass(house_state=state, perimeter_cameras=list(CAMS))
        mgr = await _setup(hass)
        step = 60 if case == "below_min" else 660  # 7 x 11 min > 60 min
        for i, cam in enumerate("abcdefgh"):
            clock.at(i * step)
            await mgr._async_handle_perimeter_trigger(_sensor(cam))
            await _spin(5)
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert len(nm.async_notify.await_args_list) == 8
    assert _storm(nm) == []


def test_teardown_resets_visit_and_cancels_tasks(clock, knobs):
    async def body():
        hass, nm = _make_hass(house_state="away", perimeter_cameras=list(CAMS))
        mgr = await _setup(hass)
        clock.at(0)
        await mgr._async_handle_perimeter_trigger(_sensor("a"))
        mgr._visit_pending = mgr._visit_token("open", Severity.HIGH, T0, "cam_b")
        t = asyncio.get_running_loop().create_task(asyncio.sleep(60))
        mgr._visit_tasks.add(t)
        await mgr.async_teardown()
        await _spin()
        # checked inside the loop: asyncio.run would cancel it anyway on exit
        cancelled = t.cancelled()
        return mgr, cancelled
    mgr, cancelled = asyncio.run(body())
    assert cancelled is True
    assert mgr._visit is None and mgr._visit_pending is None
    assert mgr._visit_tasks == set()
