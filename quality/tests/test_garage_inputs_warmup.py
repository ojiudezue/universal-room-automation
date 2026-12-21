"""GARAGE-ARRIVE-DEPART-AUTO-1 (v5.109.7): the per-door inputs cache is warmed
by the controller tick, so the published snapshot and the Garage cameras
options page show the derived cameras before any door event.

Bug class guarded: #53 computed-but-not-consumed (the derivation existed but
nothing ran it until a door moved). Drill: delete the warm-up loop in
async_tick -> test_tick_with_doors_closed_warms_the_cache goes RED.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from _lockout_harness import load

import test_garage_completion as GC
import test_garage_moving_car as MC

const = load("const")


@pytest.mark.asyncio
async def test_tick_with_doors_closed_warms_the_cache():
    r = await MC.make()  # door closed, nothing has called door_inputs
    r.ctrl._inputs_cache.clear()
    assert r.ctrl.snapshot()["garage_auto_car_sources"] == {}
    await r.ctrl.async_tick()
    assert set(r.ctrl._inputs_cache) == {MC.DOOR}
    snap = r.ctrl.snapshot()["garage_auto_car_sources"][MC.DOOR]
    assert snap == {"cameras": [MC.CAM_IN], "source": "derived", "health": []}
    assert MC.closes(r.w) == [] and MC.opens(r.w) == []


@pytest.mark.asyncio
async def test_warm_up_runs_in_observation_mode_and_auto_close_off(monkeypatch):
    r = await MC.make()
    r.ctrl._inputs_cache.clear()
    r.sc.observation_mode = True
    monkeypatch.setattr(r.ctrl, "auto_close_enabled", lambda: False)
    await r.ctrl.async_tick()
    assert r.ctrl.snapshot()["garage_auto_car_sources"][MC.DOOR]["source"] == "derived"


@pytest.mark.asyncio
async def test_warm_up_failure_does_not_break_the_tick(monkeypatch):
    r = await MC.make()
    seen = []

    def boom(door):
        raise RuntimeError("x")

    monkeypatch.setattr(r.ctrl, "door_inputs", boom)
    monkeypatch.setattr(r.ctrl, "_tripwire_d1", lambda now: seen.append(now))
    await r.ctrl.async_tick()
    assert len(seen) == 1


@pytest.mark.asyncio
async def test_options_page_resolves_when_cache_is_empty():
    cls = GC._step()
    car = SimpleNamespace(cameras=["camera.bay_a"], source="derived")
    calls = []

    def door_inputs(door):
        calls.append(door)
        return SimpleNamespace(car=car)

    fake = GC._car_fake({"security_garage_entities": [GC.DOOR_A]}, cache={})
    ga = fake.hass.data[const.DOMAIN]["coordinator_manager"].coordinators["security"].garage_auto
    ga.door_inputs = door_inputs
    form = await cls.async_step_coordinator_security_garage(fake, None)
    assert calls == [GC.DOOR_A]
    assert form["ph"]["car_derived"] == (
        "Car cameras in use now - Garage A: camera.bay_a (derived).")


@pytest.mark.asyncio
async def test_tick_before_ha_running_leaves_cache_empty():
    """Review MED-1: no warm-up while HA is still starting."""
    r = await MC.make()
    r.w.hass.data[const.DOMAIN]["room_ga"] = object()  # room loaded: only the gate stops it
    r.ctrl._inputs_cache.clear()
    r.w.hass.is_running = False
    await r.ctrl.async_tick()
    assert r.ctrl._inputs_cache == {}
    r.w.hass.is_running = True
    await r.ctrl.async_tick()
    assert set(r.ctrl._inputs_cache) == {MC.DOOR}


@pytest.mark.asyncio
async def test_room_without_coordinator_at_boot_is_not_cached():
    """Review MED-1: a garage room not set up yet (no coordinator in
    hass.data) gives an uncached result; once it loads, it caches with the
    room coordinator in room_coords."""
    r = await MC.make()
    r.ctrl._inputs_cache.clear()
    r.w.hass.is_running = False
    res = r.ctrl.door_inputs(MC.DOOR)
    assert res.room_coords == [] and res.car.source == "derived"
    assert MC.DOOR not in r.ctrl._inputs_cache
    room = object()
    r.w.hass.data[const.DOMAIN]["room_ga"] = room
    res2 = r.ctrl.door_inputs(MC.DOOR)
    assert res2.room_coords == [room]
    assert r.ctrl._inputs_cache[MC.DOOR] is res2


@pytest.mark.asyncio
async def test_missing_room_coordinator_after_start_still_caches():
    """Once HA is running a missing coordinator is a failed/disabled room:
    cached as before this cycle (no re-resolve on every call)."""
    r = await MC.make()
    r.ctrl._inputs_cache.clear()
    res = r.ctrl.door_inputs(MC.DOOR)
    assert res.room_coords == []
    assert r.ctrl._inputs_cache[MC.DOOR] is res


@pytest.mark.asyncio
async def test_dropped_approach_camera_warns_once_per_key(caplog):
    import logging
    r = await GC.make(approach={GC.DOOR_A: [GC.CAM_ROOM, GC.CAM_OUT]})
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            r.ctrl._inputs_cache.clear()
            assert r.ctrl.door_inputs(GC.DOOR_A).rejected_cameras == {GC.CAM_ROOM: "room_camera"}
    msgs = [m for m in caplog.messages if "Garage auto: approach camera" in m]
    assert len(msgs) == 1 and GC.CAM_ROOM in msgs[0]
