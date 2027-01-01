"""PERIMETER-ALERT-STORM-AWAY-1 D2: close the in-flight race (INV-RACE).

The per-camera in-flight key is reserved in the same synchronous step as the
check, before the first await, and released on every exit by its single
owner. Today's measured defect: 29 same-camera pairs < 10 s apart, the two
NVR legs of one camera (`g5_bullet_person_detected` (Protect) and
`g5_bullet_person_occupancy_2` (Frigate 2)) both dispatched because the key
was only added after the snapshot / enrichment awaits.

Every test drives the real `_async_handle_perimeter_trigger`. The only seam
patched is the snapshot await (`_await_edge_capture`), used to hold a
trigger inside the window where the old code had no reservation.
"""
from __future__ import annotations

import asyncio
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

PROTECT = "binary_sensor.g5_bullet_person_detected"
FRIGATE2 = "binary_sensor.g5_bullet_person_occupancy_2"


@pytest.fixture(autouse=True)
def _visit_gate_off(monkeypatch):
    """D2 is about the per-camera key; keep the house-wide visit gate out of
    the way (kill switch) so a second dispatch is visible when the race
    reopens. The visit gate's own exits are covered in the parametrized
    exit test below with the gate ON."""
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_GAP_S", 0)


async def _setup():
    hass, nm = _make_hass(house_state="away", perimeter_cameras=["camera.g5_bullet"])
    mgr = PerimeterAlertManager(hass)
    await mgr.async_setup()
    hass.async_create_task = (
        lambda coro, *a, **k: asyncio.get_running_loop().create_task(coro)
    )
    return hass, nm, mgr


def _slow_capture(gate: asyncio.Event):
    async def _cap(_eid):
        await gate.wait()
        return None
    return _cap


def test_concurrent_nvr_legs_one_dispatch():
    async def body():
        hass, nm, mgr = await _setup()
        assert mgr._camera_key_for_sensor(PROTECT) == mgr._camera_key_for_sensor(FRIGATE2)
        gate = asyncio.Event()
        mgr._await_edge_capture = _slow_capture(gate)
        a = asyncio.create_task(mgr._async_handle_perimeter_trigger(PROTECT))
        await asyncio.sleep(0.05)  # second leg 50 ms later, A still awaiting
        b = asyncio.create_task(mgr._async_handle_perimeter_trigger(FRIGATE2))
        await asyncio.sleep(0.01)
        gate.set()
        await asyncio.gather(a, b)
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert nm.async_notify.await_count == 1
    assert nm.async_notify.await_args.kwargs["location"] == PROTECT
    assert mgr._dispatch_in_flight == set()


def test_loser_does_not_release_owner_key():
    async def body():
        hass, nm, mgr = await _setup()
        gate = asyncio.Event()
        mgr._await_edge_capture = _slow_capture(gate)
        a = asyncio.create_task(mgr._async_handle_perimeter_trigger(PROTECT))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        await mgr._async_handle_perimeter_trigger(FRIGATE2)  # loser returns
        owner_key_held = "g5_bullet" in mgr._dispatch_in_flight
        gate.set()
        await a
        return mgr, nm, owner_key_held
    mgr, nm, held = asyncio.run(body())
    assert held is True
    assert nm.async_notify.await_count == 1
    assert mgr._dispatch_in_flight == set()


def test_gate_hold_does_not_double_release(monkeypatch):
    """A demote gate's hold re-adds the key (idempotent) and the real
    `_async_hold` waits; a sibling leg during the hold is a loser; after the
    owner dispatches the key is gone exactly once and a later trigger (past
    cooldown) dispatches normally."""
    scheduled = []
    monkeypatch.setattr(
        _perimeter, "async_call_later",
        lambda hass, delay, cb: scheduled.append(cb) or (lambda: None),
    )

    async def body():
        hass, nm, mgr = await _setup()

        async def _gate(cam_key, entity_id, now, severity, exemption_active):
            mgr._dispatch_in_flight.add(cam_key)  # the gate's idempotent add
            ok = await mgr._async_hold(cam_key, 5.0)
            return severity, True, ok

        mgr._apply_single_source_gate = _gate
        a = asyncio.create_task(mgr._async_handle_perimeter_trigger(PROTECT))
        for _ in range(5):
            await asyncio.sleep(0)
        assert "g5_bullet" in mgr._dispatch_in_flight
        await mgr._async_handle_perimeter_trigger(FRIGATE2)
        assert "g5_bullet" in mgr._dispatch_in_flight
        scheduled[-1](None)  # release the hold
        await a
        return mgr, nm
    mgr, nm = asyncio.run(body())
    assert nm.async_notify.await_count == 1
    assert mgr._dispatch_in_flight == set()


# --- every exit releases the key ---------------------------------------------

async def _exit_fold(mgr, nm, hass):
    _perimeter.PERIMETER_VISIT_GAP_S = 900
    mgr._visit = {
        "opened_at": _perimeter.dt_util.now(),
        "last_seen_at": _perimeter.dt_util.now(),
        "max_severity_sent": Severity.CRITICAL, "first_camera": "x",
        "cameras_seen": {"x"}, "folded_count": 0,
    }
    await mgr._async_handle_perimeter_trigger(PROTECT)
    assert nm.async_notify.await_count == 0
    assert mgr._last_gate_decisions["g5_bullet"]["visit"]["reason"] == "folded"


async def _exit_hold(mgr, nm, hass):
    _perimeter.PERIMETER_VISIT_GAP_S = 900
    mgr._visit_pending = mgr._visit_token(
        "open", Severity.CRITICAL, _perimeter.dt_util.now(), "x",
    )
    await mgr._async_handle_perimeter_trigger(PROTECT)
    assert nm.async_notify.await_count == 0
    assert mgr._visit_pending["held"]["entity_id"] == PROTECT


async def _exit_nm_absent(mgr, nm, hass):
    nm.enabled = False
    await mgr._async_handle_perimeter_trigger(PROTECT)
    assert nm.async_notify.await_count == 0


async def _exit_notify_raises(mgr, nm, hass):
    nm.async_notify.side_effect = RuntimeError("boom")
    await mgr._async_handle_perimeter_trigger(PROTECT)
    assert nm.async_notify.await_count == 1


async def _exit_teardown_short_circuit(mgr, nm, hass):
    async def _cap(_eid):
        hass.is_stopping = True
        return None
    mgr._await_edge_capture = _cap
    await mgr._async_handle_perimeter_trigger(PROTECT)
    assert nm.async_notify.await_count == 0


async def _exit_snapshot_raises(mgr, nm, hass):
    async def _cap(_eid):
        raise RuntimeError("snapshot boom")
    mgr._await_edge_capture = _cap
    with pytest.raises(RuntimeError):
        await mgr._async_handle_perimeter_trigger(PROTECT)


async def _exit_gate_not_proceed(mgr, nm, hass):
    async def _gate(cam_key, entity_id, now, severity, exemption_active):
        return severity, False, False  # not held, do not proceed
    mgr._apply_single_source_gate = _gate
    await mgr._async_handle_perimeter_trigger(PROTECT)
    assert nm.async_notify.await_count == 0


async def _exit_success(mgr, nm, hass):
    await mgr._async_handle_perimeter_trigger(PROTECT)
    assert nm.async_notify.await_count == 1


@pytest.mark.parametrize("exit_fn", [
    _exit_fold, _exit_hold, _exit_nm_absent, _exit_notify_raises,
    _exit_teardown_short_circuit, _exit_snapshot_raises,
    _exit_gate_not_proceed, _exit_success,
], ids=lambda f: f.__name__)
def test_inflight_released_on_every_exit(exit_fn, monkeypatch):
    # _exit_fold / _exit_hold flip the module knob; monkeypatch restores it.
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_GAP_S", 0)
    # Follow-ups off: _exit_fold pins the plain fold exit (no linker here).
    monkeypatch.setattr(_perimeter, "PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT", 0)

    async def body():
        hass, nm, mgr = await _setup()
        await exit_fn(mgr, nm, hass)
        return mgr
    mgr = asyncio.run(body())
    assert mgr._dispatch_in_flight == set()
