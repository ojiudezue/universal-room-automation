"""GARAGE-ARRIVE-DEPART-AUTO-1 D1 + D2 (PLANNING_garage_arrive_depart.md rev 2).

Drives the REAL SecurityCoordinator (evaluate / sweep / lockdown / drain) and
the REAL GarageAutoController (D1 tick, D2 person listener, the single command
helper) on the lockout World harness: injected clock, timers and state
trackers, a recording service stream, room config entries, and fake entity /
device REGISTRIES (the controller resolves platform and area only through
them). Assertions are on the recorded ``cover.*`` service calls. No source
greps. Boundaries are literals (300 s = 5 min, 1200 s = 20 min, 600 s hold-off,
60 s departure delay, 10 s edge hold, 20 s vehicle clear), never the imported
constants.

Bug classes guarded: #53 (computed-but-not-consumed: every gate is anchored
by a test that fails when that one gate is removed), suppression-needs-a-
discharge (hold-off / dwell / vehicle wait each re-fire on the tick).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from _lockout_harness import TZ, FakeEntry, World, load, settle

const = load("const")
sec = load("domain_coordinators.security")
GA = load("domain_coordinators.security_garage_auto")
AE = load("arrival_edges")

DOOR_A = "cover.konnected_f0f5bd523b00_garage_door"
DOOR_B = "cover.ratgdov25i_dbfe2a_door"
MOT = "binary_sensor.garage_a_motion"
PRES = "binary_sensor.garage_a_presence"
MOT_B = "binary_sensor.garage_b_motion"
PRES_B = "binary_sensor.garage_b_presence"
VEH = "binary_sensor.garage_a_cam_vehicle"
CAM = "camera.garage_a"
P = "person.resident"
T0 = datetime(2026, 12, 20, 10, 0, 0, tzinfo=TZ)
LONG_AGO = T0 - timedelta(hours=2)


class _Reg:
    def __init__(self, entries):
        self._e = entries

    def async_get(self, key):
        return self._e.get(key)


class _NM:
    def __init__(self):
        self.pages: list[dict] = []

    async def async_notify(self, **kw):
        self.pages.append(kw)
        return True


class _Calibrator:
    def __init__(self, world):
        self.notes: list[tuple] = []
        self._w = world

    def note_ura_command(self, target, service, now, source):
        # Seam C4: the note must exist BEFORE the service call is recorded.
        self.notes.append((target, service, now, source, len(self._w.calls)))


def _opts(**over):
    opts = {
        "security_garage_entities": [DOOR_A, DOOR_B],
        "security_coordinator_enabled": True,
    }
    opts.update(over)
    return opts


def _room(entry_id, area, motion=(), presence=(), cams=()):
    return FakeEntry(
        {"entry_type": "room", "room_name": entry_id, "area_id": area,
         "motion_sensors": list(motion), "presence_sensors": list(presence),
         "room_cameras": list(cams)},
        {}, entry_id=entry_id,
    )


async def make(
    *, opts=None, motion=(MOT,), presence=(PRES,), cams=(), vehicle=(),
    platform_a="esphome", room_b=True, door_a="closed", door_b="closed",
    person="home",
):
    w = World(T0, opts if opts is not None else _opts(),
              entry_type=const.ENTRY_TYPE_COORDINATOR_MANAGER)
    w.extra_entries.append(_room("room_ga", "garage_a", motion, presence, cams))
    if room_b:
        w.extra_entries.append(_room("room_gb", "garage_b", (MOT_B,), (PRES_B,)))
    nm = _NM()
    w.hass.data[const.DOMAIN] = {
        "coordinator_manager": SimpleNamespace(house_state="home_day"),
        "notification_manager": nm,
    }
    w.hass.states.async_all = (
        lambda domain=None: [s for e, s in w.hass.states._s.items()
                             if domain is None or e.startswith(domain + ".")]
    )
    ents = {
        DOOR_A: SimpleNamespace(platform=platform_a, area_id=None, device_id="dev_a"),
        DOOR_B: SimpleNamespace(platform="esphome", area_id="garage_b", device_id="dev_b"),
    }
    devs = {"dev_a": SimpleNamespace(area_id="garage_a"),
            "dev_b": SimpleNamespace(area_id="garage_b")}
    er, dr = _Reg(ents), _Reg(devs)
    w.seed(DOOR_A, door_a, {"device_class": "garage"}, LONG_AGO)
    w.seed(DOOR_B, door_b, {"device_class": "garage"}, LONG_AGO)
    for eid in (*motion, *presence, MOT_B, PRES_B, *vehicle):
        w.seed(eid, "off", {}, LONG_AGO)
    src = "device_tracker.resident_phone"
    w.seed(src, person, {}, LONG_AGO)
    w.seed(P, person, {"source": src}, LONG_AGO)

    def _close_hook(domain, service, eid):
        if domain == "cover" and service == "close_cover":
            w.set_state(eid, "closing")

    w.call_hooks.append(_close_hook)
    sc = sec.SecurityCoordinator(w.hass, lock_entities=[], garage_entities=[DOOR_A, DOOR_B])
    sc.compliance_tracker = None
    intervals: list = []

    def _interval(hass, cb, delta):
        intervals.append((cb, delta))
        return lambda: None

    ctrl = GA.GarageAutoController(
        w.hass, sc, now=w.clock, call_later=w.call_later,
        track_state=w.track_state, track_interval=_interval,
        entity_registry=lambda: er, device_registry=lambda: dr,
        camera_legs=lambda cams_: ([], list(vehicle)),
    )
    sc._garage_auto = ctrl
    await ctrl.async_setup()
    return SimpleNamespace(w=w, sc=sc, ctrl=ctrl, nm=nm, ents=ents, intervals=intervals)


def closes(w, door=None):
    return [c[2] for c in w.calls
            if c[0] == "cover" and c[1] == "close_cover" and (door is None or c[2] == door)]


async def at(r, seconds):
    """Move the clock to T0 + seconds (firing timers) and run one tick."""
    target = T0 + timedelta(seconds=seconds)
    await r.w.advance((target - r.w.now).total_seconds())
    await r.ctrl.async_tick()
    await settle()


async def sweep(r):
    intent = sec.Intent(source="periodic_lock_check", entity_id="", data={},
                        coordinator_id="security")
    return await r.sc.evaluate([intent], {})


def open_door(r, door=DOOR_A):
    r.w.set_state(door, "opening")
    r.w.set_state(door, "open")


NO_HOLD = {"garage_manual_open_holdoff_min": 0}


# ------------------------------------------------------------------ D1


@pytest.mark.asyncio
async def test_empty_garage_closes_after_dwell():
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)  # T0
    await at(r, 299)
    assert closes(r.w) == []
    await at(r, 300)
    assert closes(r.w) == [DOOR_A]
    assert r.ctrl.last_decision["reason"] == "empty_garage"
    assert r.ctrl.last_decision["outcome"] == "sent"


@pytest.mark.asyncio
async def test_d1_interval_callback_runs_the_tick():
    """Wire-in anchor: the registered interval callback drives D1."""
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    await r.w.advance(300)
    assert len(r.intervals) == 1
    cb, delta = r.intervals[0]
    assert delta == timedelta(seconds=30)
    cb(r.w.now)
    await settle()
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_motion_restarts_dwell():
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    await at(r, 240)
    r.w.set_state(MOT, "on")
    await at(r, 250)
    r.w.set_state(MOT, "off")  # motion ended at T0+250
    await at(r, 300)
    assert closes(r.w) == []
    await at(r, 549)
    assert closes(r.w) == []
    await at(r, 550)
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_occupied_input_blocks_close():
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    r.w.set_state(PRES, "on")
    await at(r, 1800)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_input_off_inside_clear_window_blocks_close():
    """INV-G3(a): an input that went off less than 120 s ago is not clear,
    even when the door has been open far longer than the dwell."""
    r = await make(opts=_opts(**NO_HOLD))
    r.ctrl._empty_dwell_s = lambda has_still: 60.0  # isolate (a) from the dwell
    open_door(r)
    r.w.set_state(PRES, "on")
    await at(r, 1000)
    assert closes(r.w) == []
    r.w.set_state(PRES, "off")  # off at T0+1000
    await at(r, 1119)
    assert closes(r.w) == []
    await at(r, 1120)
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_no_close_when_occupancy_input_unavailable():
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    r.w.set_state(PRES, "unavailable")
    await at(r, 1800)
    assert closes(r.w) == []
    pages = [p for p in r.nm.pages if p["hazard_type"] == "garage_input_dead"]
    assert len(pages) == 1  # once per input per day, past the boot grace
    await at(r, 1900)
    assert len([p for p in r.nm.pages if p["hazard_type"] == "garage_input_dead"]) == 1


@pytest.mark.asyncio
async def test_boot_no_dead_input_nm_inside_grace():
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    r.w.set_state(PRES, "unavailable")
    await at(r, 599)
    assert [p for p in r.nm.pages if p["hazard_type"] == "garage_input_dead"] == []
    await at(r, 600)
    assert len([p for p in r.nm.pages if p["hazard_type"] == "garage_input_dead"]) == 1


class _RoomCoord:
    """A room coordinator as camera_stream_health sees it (real fold)."""

    def __init__(self, quarantined=(), occupied=False):
        self._camera_stream_health = object()
        self.quarantined = set(quarantined)
        self.data = {"occupied": occupied}

    def camera_input_room_quarantined(self, eid):
        return eid in self.quarantined


@pytest.mark.asyncio
async def test_quarantined_input_blocks_close():
    r = await make(opts=_opts(**NO_HOLD))
    room = _RoomCoord(quarantined={MOT})
    r.w.hass.data[const.DOMAIN]["room_ga"] = room
    r.ctrl._inputs_cache.clear()
    open_door(r)
    await at(r, 1800)
    assert closes(r.w) == []
    assert "input_quarantined:" + MOT in r.ctrl.close_blockers(DOOR_A)
    room.quarantined.clear()
    await at(r, 1830)
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_room_fused_occupancy_blocks_close():
    r = await make(opts=_opts(**NO_HOLD))
    room = _RoomCoord(occupied=True)
    r.w.hass.data[const.DOMAIN]["room_ga"] = room
    r.ctrl._inputs_cache.clear()
    open_door(r)
    await at(r, 1800)
    assert closes(r.w) == []
    room.data["occupied"] = False
    await at(r, 1830)
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_motion_only_garage_uses_long_dwell():
    r = await make(opts=_opts(**NO_HOLD), presence=())
    open_door(r)
    await at(r, 300)
    assert closes(r.w) == []
    await at(r, 1199)
    assert closes(r.w) == []
    await at(r, 1200)
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_garage_without_room_is_inert_for_d1():
    r = await make(opts=_opts(**NO_HOLD), room_b=False)
    open_door(r, DOOR_B)
    await at(r, 7200)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_kill_switch_off_no_close():
    r = await make(opts=_opts(garage_auto_close_enabled=False, **NO_HOLD))
    open_door(r)
    await at(r, 1800)
    assert closes(r.w) == []
    await sweep(r)  # the sweep is not under the D1/D2 kill
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_observation_mode_logs_would_close():
    r = await make(opts=_opts(**NO_HOLD))
    r.sc.observation_mode = True
    open_door(r)
    await at(r, 300)
    assert closes(r.w) == []
    assert r.ctrl.last_decision["outcome"] == "observation"
    assert await sweep(r) == []
    assert closes(r.w) == []
    assert r.sc._pending_garage_closes == []


@pytest.mark.asyncio
async def test_close_retry_cap_stops_d1_and_pages_once():
    r = await make(opts=_opts(**NO_HOLD))
    r.w.call_hooks.clear()  # the door ignores every close
    open_door(r)
    t = 300
    for _ in range(6):
        await at(r, t)
        t += 31  # past the read-back window each time
    assert len(closes(r.w)) == 3
    assert len([p for p in r.nm.pages if p["hazard_type"] == "garage_close_failed"]) == 1


# ------------------------------------------------- helper (INV-G4 / G6)


@pytest.mark.asyncio
async def test_close_refused_on_unknown_door_state():
    r = await make(opts=_opts(**NO_HOLD), door_a="unknown")
    assert await r.ctrl.request_close(DOOR_A, "sweep") == "door_state_unknown"
    await settle()
    assert closes(r.w) == []
    assert len([p for p in r.nm.pages if p["hazard_type"] == "garage_door_unhealthy"]) == 1


@pytest.mark.asyncio
async def test_close_refused_on_unverified_platform():
    r = await make(opts=_opts(**NO_HOLD), platform_a="tuya")
    open_door(r)
    await at(r, 1800)
    await sweep(r)
    assert closes(r.w) == []
    assert r.ctrl.last_decision["outcome"] == "unverified_platform"
    # The lockdown (alert) honours INV-G6 too.
    r.sc._generate_lockdown_actions("x")
    await r.sc._drain_garage_closes()
    assert closes(r.w, DOOR_A) == []


@pytest.mark.asyncio
async def test_close_refused_on_stuck_travel():
    r = await make(opts=_opts(**NO_HOLD))
    r.w.set_state(DOOR_A, "closing")  # T0
    await at(r, 46)
    assert r.ctrl._unhealthy.get(DOOR_A) == "door_stuck"
    assert await r.ctrl.request_close(DOOR_A, "sweep") == "door_stuck"
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_sweep_and_d1_same_tick_one_command():
    r = await make(opts=_opts(**NO_HOLD))
    r.w.call_hooks.clear()  # door stays "open" after the command
    open_door(r)
    await at(r, 300)  # D1 sends
    assert closes(r.w) == [DOOR_A]
    await sweep(r)  # same minute
    assert closes(r.w) == [DOOR_A]
    assert r.ctrl.last_decision["outcome"] == "readback_window"


@pytest.mark.asyncio
async def test_in_flight_lock_refuses_second_command():
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    await r.w.advance(1800)
    lock = r.ctrl._locks.setdefault(DOOR_A, GA.asyncio.Lock())
    await lock.acquire()
    try:
        out = await GA.asyncio.wait_for(r.ctrl.request_close(DOOR_A, "sweep"), 1.0)
        assert out == "in_flight"
    finally:
        lock.release()
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_every_garage_command_notes_ledger():
    r = await make(opts=_opts(**NO_HOLD))
    cal = _Calibrator(r.w)
    r.w.hass.data[const.DOMAIN]["decision_calibrator"] = cal
    open_door(r)
    await at(r, 300)  # D1
    r.w.set_state(DOOR_A, "closed")
    open_door(r, DOOR_B)
    await r.w.advance(400)
    await sweep(r)  # sweep closes B
    r.sc._generate_lockdown_actions("alert")  # lockdown on A (closed: refused)
    await r.sc._drain_garage_closes()
    sent = [(c[2]) for c in r.w.calls if c[0] == "cover"]
    assert sent == [DOOR_A, DOOR_B]
    assert [(n[0], n[1], n[3]) for n in cal.notes] == [
        (DOOR_A, "close_cover", "empty_garage"),
        (DOOR_B, "close_cover", "sweep"),
    ]
    # Each note was taken before its call was recorded.
    assert [n[4] for n in cal.notes] == [0, 1]
    assert [e["source"] for e in r.ctrl.ledger] == ["empty_garage", "sweep"]


# ------------------------------------------------------------ sweep


@pytest.mark.asyncio
async def test_sweep_routes_through_helper():
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    await r.w.advance(1800)
    actions = await sweep(r)
    assert not any(getattr(a, "service", "").startswith("cover.") for a in actions)
    assert closes(r.w) == [DOOR_A]
    assert r.ctrl.last_decision["reason"] == "sweep"


@pytest.mark.asyncio
async def test_sweep_respects_holdoff():
    r = await make()  # default hold-off 10 min
    open_door(r)  # manual open at T0
    await r.w.advance(599)
    await sweep(r)
    assert closes(r.w) == []
    assert r.sc._last_lock_sweep["garage_held"] == [DOOR_A]
    assert r.sc._lock_retry_episodes.get(DOOR_A) is None  # no retry spent
    await r.w.advance(1)
    await sweep(r)
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_sweep_respects_occupancy():
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    r.w.set_state(PRES, "on")
    await r.w.advance(1800)
    await sweep(r)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_close_rechecks_clear_after_await():
    """The sweep queued the door while clear; occupancy rose before the
    drain: the helper re-checks and sends nothing."""
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    await r.w.advance(1800)
    await r.sc._evaluate_lock_check()
    assert (DOOR_A, "sweep", False) in r.sc._pending_garage_closes
    r.w.set_state(PRES, "on")
    await r.sc._drain_garage_closes()
    assert closes(r.w) == []
    assert r.ctrl.last_decision["outcome"] == "blocked"


@pytest.mark.asyncio
async def test_lockdown_respects_occupancy_unless_alert():
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    r.w.set_state(PRES, "on")
    await r.w.advance(60)
    r.sc._generate_lockdown_actions("non-alert", alert=False)
    await r.sc._drain_garage_closes()
    assert closes(r.w) == []
    # Both real lockdown callers are security alerts: the census intent path.
    r.sc._sanction_checker = SimpleNamespace(has_unknown_persons=lambda ctx: True)
    intent = sec.Intent(source="census_update", entity_id="", data={},
                        coordinator_id="security")
    actions = await r.sc.evaluate([intent], {})
    assert not any(getattr(a, "service", "") == "cover.close_cover" for a in actions)
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_helper_missing_drops_queued_close():
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    await r.w.advance(1800)
    r.sc._garage_auto = None
    await sweep(r)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_manual_open_stamps_holdoff():
    r = await make()
    open_door(r)
    assert r.ctrl._holdoff_until[DOOR_A] == T0 + timedelta(seconds=600)
    # A URA open within the attribution window is not a manual open.
    r.w.set_state(DOOR_A, "closed")
    r.ctrl._holdoff_until.clear()
    r.ctrl._last_cmd[DOOR_A] = ("open_cover", r.w.now)
    open_door(r)
    assert DOOR_A not in r.ctrl._holdoff_until


@pytest.mark.asyncio
async def test_holdoff_zero_is_off():
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    assert DOOR_A not in r.ctrl._holdoff_until


@pytest.mark.asyncio
async def test_d1_waits_out_manual_holdoff():
    r = await make()  # hold-off 10 min > dwell 5 min
    open_door(r)
    await at(r, 599)
    assert closes(r.w) == []
    await at(r, 600)
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_restart_keeps_holdoff_of_recent_open():
    """A door opened 2 min before setup keeps its hold-off (state-derived)."""
    w_open = T0 - timedelta(seconds=120)
    r = await make()
    r.w.seed(DOOR_A, "open", {"device_class": "garage"}, w_open)
    ctrl2 = GA.GarageAutoController(
        r.w.hass, r.sc, now=r.w.clock, call_later=r.w.call_later,
        track_state=r.w.track_state, track_interval=lambda *a: (lambda: None),
        entity_registry=r.ctrl._er_fn, device_registry=r.ctrl._dr_fn,
        camera_legs=lambda c: ([], []),
    )
    await ctrl2.async_setup()
    assert ctrl2._holdoff_until[DOOR_A] == w_open + timedelta(seconds=600)


@pytest.mark.asyncio
async def test_vehicle_edge_blocks_20s_then_parked_car_never_blocks():
    """INV-C6 (garage completion B1d): a vehicle EDGE (the state changed
    within 20 s) blocks; a steady `on` (parked car on the laser / camera)
    never blocks a close."""
    # The door-open edge anchors the 300 s still-sensor dwell; after it the
    # vehicle leg is the ONLY thing between the open door and a close.
    r = await make(opts=_opts(**NO_HOLD), cams=(CAM,), vehicle=(VEH,))
    open_door(r)
    await at(r, 290)
    r.w.set_state(VEH, "on")  # edge at T0+290
    await at(r, 300)  # dwell met; edge 10 s ago
    assert closes(r.w) == []
    assert r.ctrl.close_blockers(DOOR_A) == [f"vehicle_edge:{VEH}"]
    await at(r, 309)  # edge 19 s ago
    assert closes(r.w) == []
    await at(r, 310)  # edge 20 s ago, VEH still steady `on` = parked
    assert closes(r.w) == [DOOR_A]
    assert r.w.hass.states.get(VEH).state == "on"


@pytest.mark.asyncio
async def test_parked_car_for_hours_never_blocks_the_empty_close():
    """INV-C6 at the extreme: `on` since long before the door opened."""
    r = await make(opts=_opts(**NO_HOLD), cams=(CAM,), vehicle=(VEH,))
    r.w.seed(VEH, "on", {}, LONG_AGO)
    open_door(r)
    await at(r, 299)
    assert closes(r.w) == [] and r.ctrl.close_blockers(DOOR_A) == []
    await at(r, 300)
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_in_bay_vehicle_sensor_on_the_cover_device_is_garage_vehicle():
    """B1a: a binary_sensor named `Vehicle detected` on the cover's own
    registry device is garage vehicle (close safety + entry), never exterior."""
    bay = "binary_sensor.ratgdov25i_dbfe2a_vehicle_detected"
    r = await make(opts=_opts(**NO_HOLD))
    r.w.seed(bay, "on", {}, LONG_AGO)
    r.ctrl._device_entities_fn = lambda did: (
        [SimpleNamespace(entity_id=bay, domain="binary_sensor",
                         original_name="Vehicle detected"),
         SimpleNamespace(entity_id="binary_sensor.ratgdov25i_dbfe2a_obstruction",
                         domain="binary_sensor", original_name="Obstruction")]
        if did == "dev_b" else []
    )
    r.ctrl._inputs_cache.clear()
    inputs = r.ctrl.door_inputs(DOOR_B)
    assert inputs.garage_vehicle == [bay]
    assert inputs.exterior_vehicle == []
    assert bay not in inputs.inputs  # never occupancy
    # Parked (steady on for hours): no blocker; an edge: blocker.
    open_door(r, DOOR_B)
    await at(r, 900)
    assert closes(r.w, DOOR_B) == [DOOR_B]


@pytest.mark.asyncio
async def test_no_garages_configured_is_inert():
    r = await make(opts=_opts(security_garage_entities=[]))
    ctrl = GA.GarageAutoController(
        r.w.hass, SimpleNamespace(_garage_entities=[], _cm_cfg=lambda: {}),
        now=r.w.clock, call_later=r.w.call_later, track_state=r.w.track_state,
        track_interval=lambda *a: pytest.fail("no tick with zero garages"),
        entity_registry=r.ctrl._er_fn, device_registry=r.ctrl._dr_fn,
    )
    n_listeners = len(r.w.listeners)
    await ctrl.async_setup()
    assert len(r.w.listeners) == n_listeners
    await ctrl.async_tick()
    assert closes(r.w) == []


# ------------------------------------------------------------------ D2


def depart(r, person=P):
    """A real departure: the source tracker moves with the person."""
    r.w.set_state("device_tracker.resident_phone", "not_home")
    r.w.set_state(person, "not_home")


@pytest.mark.asyncio
async def test_departure_edge_fast_close():
    r = await make()  # manual hold-off ON (10 min): the bound departure skips it
    open_door(r)  # T0, manual open
    await at(r, 30)
    depart(r)  # edge at T0+30
    await r.w.advance(59)  # T0+89 = edge+59
    await settle()
    assert closes(r.w) == []
    await r.w.advance(1)  # edge+60
    await settle()
    assert closes(r.w) == [DOOR_A]
    assert r.ctrl.last_decision["reason"] == "departure"


@pytest.mark.asyncio
async def test_departure_close_s_zero_is_off():
    r = await make(opts=_opts(garage_depart_close_s=0))
    open_door(r)
    await at(r, 30)
    depart(r)
    await r.w.advance(120)
    await settle()
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_departure_waits_for_vehicle_edge_to_age():
    """D2 + INV-C6: the departing car's edge in the door path holds the
    close 20 s; the leg staying `on` afterwards (the other parked car) does
    not."""
    r = await make(cams=(CAM,), vehicle=(VEH,))
    open_door(r)
    await at(r, 30)
    depart(r)
    await at(r, 85)
    r.w.set_state(VEH, "on")  # the departing car crosses the leg at T0+85
    await at(r, 90)  # edge+60 departure delay; vehicle edge 5 s ago
    assert closes(r.w) == []
    await at(r, 104)  # 19 s
    assert closes(r.w) == []
    await at(r, 105)  # 20 s: steady `on` no longer blocks
    assert closes(r.w) == [DOOR_A]
    assert r.ctrl.last_decision["reason"] == "departure"


@pytest.mark.asyncio
async def test_departure_with_occupied_garage_no_close():
    r = await make()
    open_door(r)
    r.w.set_state(PRES, "on")
    await at(r, 30)
    depart(r)
    await at(r, 300)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_departure_only_closes_bound_door():
    r = await make(opts=_opts(garage_empty_close_min=60))  # D1 out of the way
    open_door(r, DOOR_B)  # B opened at T0: 700 s before the edge
    await r.w.advance(670)
    open_door(r, DOOR_A)  # A opened at T0+670
    await at(r, 700)
    depart(r)  # edge T0+700
    await at(r, 760)
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_ipad_blip_departure_no_close():
    """Recorded blip shape: sub-second home -> not_home -> home."""
    r = await make()
    open_door(r)
    await at(r, 30)
    depart(r)
    r.w.set_state(P, "home")  # back inside the 10 s hold
    assert r.ctrl._depart_hold == {}
    await at(r, 300)
    assert closes(r.w) == []
    assert r.ctrl._depart_pending == {}


@pytest.mark.asyncio
async def test_departure_blip_back_at_hold_edge():
    """A return 9 s after the edge still cancels; 10 s holds the edge."""
    r = await make()
    open_door(r)
    await at(r, 30)
    depart(r)
    await r.w.advance(9)
    r.w.set_state(P, "home")
    await at(r, 300)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_stale_source_departure_ignored():
    r = await make()
    open_door(r)
    await at(r, 30)
    # The person flips but its source tracker last changed two hours ago.
    r.w.set_state(P, "not_home")
    await at(r, 300)
    assert closes(r.w) == []
    assert r.ctrl._depart_pending == {}


@pytest.mark.asyncio
async def test_teardown_cancels_timers_and_listeners():
    r = await make()
    open_door(r)
    await at(r, 30)
    depart(r)
    await r.ctrl.async_teardown()
    await r.w.advance(120)
    await settle()
    assert closes(r.w) == []


# ------------------------------------------------- stale_source_departure


class _S:
    def __init__(self, state, attrs=None, lc=None):
        self.state = state
        self.attributes = dict(attrs or {})
        self.last_changed = lc


def test_stale_source_departure_pure():
    src = "device_tracker.phone"
    fresh = {src: _S("not_home", lc=T0)}
    p = _S("not_home", {"source": src}, T0 + timedelta(seconds=10))
    assert AE.stale_source_departure(fresh.get, P, 10.0, person_state=p) is False
    p2 = _S("not_home", {"source": src}, T0 + timedelta(seconds=11))
    assert AE.stale_source_departure(fresh.get, P, 10.0, person_state=p2) is True
    assert AE.stale_source_departure(fresh.get, P, 10.0,
                                     person_state=_S("not_home", {}, T0)) is True
    assert AE.stale_source_departure(fresh.get, P, 10.0,
                                     person_state=_S("home", {"source": src}, T0)) is False
    assert AE.stale_source_departure(
        {}.get, P, 10.0, person_state=_S("not_home", {"source": src}, T0)) is True


# ------------------------------------------- Amendment 2 (no healthy input)

NM_MOD = load("domain_coordinators.notification_manager")


def _asks(r):
    return [p for p in r.nm.pages if p["hazard_type"] == "garage_open_unconfirmed"]


@pytest.mark.asyncio
async def test_no_healthy_input_asks_once_per_episode_never_closes():
    r = await make(room_b=False)  # Garage B: no room, no input at all
    open_door(r, DOOR_B)
    await at(r, 1199)
    assert _asks(r) == []
    await at(r, 1200)
    asks = _asks(r)
    assert len(asks) == 1
    assert asks[0]["companion_actions"] == [
        {"action": "URA_GARAGE_CLOSE|" + DOOR_B, "title": "Close"}]
    await at(r, 3600)
    await sweep(r)
    await settle()
    assert closes(r.w) == []
    assert len(_asks(r)) == 1  # no repeat inside the episode
    r.w.set_state(DOOR_B, "closed")
    open_door(r, DOOR_B)  # new episode at T0+3600
    await at(r, 3600 + 1200)
    assert len(_asks(r)) == 2


@pytest.mark.asyncio
async def test_unavailable_inputs_ask_and_never_close():
    r = await make(opts=_opts(**NO_HOLD))
    r.w.set_state(MOT, "unavailable")
    r.w.set_state(PRES, "unavailable")
    open_door(r)
    await at(r, 1200)
    await sweep(r)
    await settle()
    assert closes(r.w) == []
    assert len(_asks(r)) == 1


@pytest.mark.asyncio
async def test_one_healthy_input_no_ask():
    r = await make(opts=_opts(**NO_HOLD))
    r.w.set_state(PRES, "unavailable")  # MOT stays healthy
    r.w.set_state(MOT, "on")  # ... and says someone is there
    open_door(r)
    await at(r, 1800)
    await settle()
    assert closes(r.w) == []
    assert _asks(r) == []


@pytest.mark.asyncio
async def test_opener_motion_alone_is_a_valid_input():
    """Amendment 2 (3): motion-class input alone closes on the long dwell."""
    r = await make(opts=_opts(**NO_HOLD), presence=())
    open_door(r)
    await at(r, 1200)
    await settle()
    assert closes(r.w) == [DOOR_A]
    assert _asks(r) == []


@pytest.mark.asyncio
async def test_every_automatic_close_is_announced_without_button():
    r = await make(opts=_opts(**NO_HOLD))
    open_door(r)
    await at(r, 300)
    await settle()
    ann = [p for p in r.nm.pages if p["hazard_type"] == "garage_auto_close"]
    assert len(ann) == 1 and "companion_actions" not in ann[0]
    r.w.set_state(DOOR_A, "closed")
    open_door(r, DOOR_B)
    await r.w.advance(400)
    await sweep(r)
    await settle()
    assert len([p for p in r.nm.pages if p["hazard_type"] == "garage_auto_close"]) == 2


@pytest.mark.asyncio
async def test_operator_close_button_routes_through_helper():
    r = await make(room_b=False)
    open_door(r, DOOR_B)
    await r.w.advance(1300)
    r.w.hass.data[const.DOMAIN]["coordinator_manager"] = SimpleNamespace(
        coordinators={"security": r.sc})
    nm_self = SimpleNamespace(hass=r.w.hass)
    NM_MOD.NotificationManager._handle_companion_action(
        nm_self, SimpleNamespace(data={"action": "URA_GARAGE_CLOSE|" + DOOR_B}))
    await settle()
    assert closes(r.w) == [DOOR_B]
    assert r.ctrl.last_decision["reason"] == "operator_button"
    # The operator's close is not re-announced.
    assert [p for p in r.nm.pages if p["hazard_type"] == "garage_auto_close"] == []


@pytest.mark.asyncio
async def test_companion_push_carries_extra_actions():
    sent = []

    class _Svc:
        async def async_call(self, domain, service, data, blocking=False, **kw):
            sent.append(data)

    self_ns = SimpleNamespace(
        _diag_send_epoch=0, _dry_run_active=False,
        hass=SimpleNamespace(services=_Svc()),
        _update_channel_health=lambda *a: None,
    )
    btn = {"action": "URA_GARAGE_CLOSE|cover.x", "title": "Close"}
    await NM_MOD.NotificationManager._send_companion(
        self_ns, "t", "m", NM_MOD.Severity.MEDIUM, "notify.mobile_app_p",
        extra_actions=[btn])
    assert sent[0]["data"]["actions"][0] == btn


@pytest.mark.asyncio
async def test_sweep_motion_only_garage_waits_dwell():
    """INV-G3(c) on the sweep path (D1 has its own dwell)."""
    r = await make(opts=_opts(**NO_HOLD), presence=())
    open_door(r)
    await r.w.advance(1199)
    await sweep(r)
    assert closes(r.w) == []
    await r.w.advance(1)
    await sweep(r)
    assert closes(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_no_ask_when_another_blocker_is_present():
    """No healthy input AND a car in the door path: no Close prompt."""
    r = await make(opts=_opts(**NO_HOLD), cams=(CAM,), vehicle=(VEH,))
    r.w.set_state(MOT, "unavailable")
    r.w.set_state(PRES, "unavailable")
    open_door(r)
    await at(r, 1190)
    r.w.set_state(VEH, "on")  # edge 10 s before the 1200 s dwell tick
    await at(r, 1200)
    await settle()
    assert _asks(r) == []
    assert closes(r.w) == []
    # INV-C6: once the edge has aged the parked car is no blocker, so the
    # no-input ask goes out (and still nothing closes).
    await at(r, 1230)
    await settle()
    assert len(_asks(r)) == 1
    assert closes(r.w) == []
