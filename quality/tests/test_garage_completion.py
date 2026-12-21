"""Garage arc completion (PLANNING_garage_arc_completion.md rev 2): B1 vehicle
split (INV-C1 exterior-only score, INV-C6 edge-only close safety), B2 per-person
binding / ring key / per-person window (INV-C2, INV-C4), the fail-safe door
choice, lead measurement + trip-wire, the operator turn-on (I0), B3 shut-by
schedule (INV-C3), the shut-by time entity and the form saves.

Drives the REAL GarageAutoController + AutoOpenController + DecisionCalibrator
on the lockout World (injected clock / timers / stores / camera device map).
The arrival producer is a stub so each gate is tested alone. Boundaries are
literals (20 s edge, 15 / 60 min, 900 s window, 60 % lead target).
"""

from __future__ import annotations

from datetime import datetime, time as dt_time, timedelta
from types import SimpleNamespace

import pytest

from _lockout_harness import TZ, FakeEntry, World, load, settle

const = load("const")
sec = load("domain_coordinators.security")
GA = load("domain_coordinators.security_garage_auto")
DC = load("domain_coordinators.decision_calibration")
AA = load("arrival_approach")
PP = load("person_profiles")

DOOR_A = "cover.ratgdo_garage_a"
DOOR_B = "cover.ratgdo_garage_b"
MOT_A, PRES_A = "binary_sensor.garage_a_motion", "binary_sensor.garage_a_presence"
MOT_B, PRES_B = "binary_sensor.garage_b_motion", "binary_sensor.garage_b_presence"
CONFIRM = "binary_sensor.garage_hallway_occupancy"
CAM_OUT = "camera.driveway"            # perimeter, exterior: accepted
CAM_ROOM = "camera.garage_a_inside"    # a room's camera: rejected
CAM_TWIN = "camera.garage_a_inside_2"  # Frigate twin of the room camera: rejected
CAM_NOPERIM = "camera.kitchen"         # not a perimeter camera: rejected
CAM_GAREA = "camera.garage_b_2"        # perimeter but in a garage door's area: rejected
VEH_OUT = "binary_sensor.driveway_vehicle"
VEH_ROOM = "binary_sensor.garage_a_inside_vehicle"
P, P2 = "person.oji", "person.ezinne"
T0 = datetime(2026, 12, 20, 17, 0, 0, tzinfo=TZ)
LONG_AGO = T0 - timedelta(hours=2)
BLACKOUT = 900
IN = {"phone_gps": "near", "in_car": "on", "house_ble": "away", "exterior_vehicle": "off"}
CAM_DEV = {CAM_OUT: "dev_drive", CAM_ROOM: "dev_ga_cam", CAM_TWIN: "dev_ga_cam",
           CAM_NOPERIM: "dev_kitchen", CAM_GAREA: "dev_gb_cam"}
LEGS = {CAM_OUT: [VEH_OUT], CAM_ROOM: [VEH_ROOM], CAM_TWIN: [VEH_ROOM],
        CAM_NOPERIM: [], CAM_GAREA: ["binary_sensor.garage_b_2_vehicle"]}


class _Reg:
    def __init__(self, e):
        self.e = e

    def async_get(self, k):
        return self.e.get(k)


class _NM:
    def __init__(self):
        self.pages = []

    async def async_notify(self, **kw):
        self.pages.append(kw)
        return True


class _Store:
    def __init__(self, data=None, fail_load=False):
        self.data = data
        self.fail_load = fail_load
        self.saves = 0

    async def async_load(self):
        if self.fail_load:
            raise OSError("x")
        return self.data

    async def async_save(self, data):
        self.saves += 1
        self.data = data

    def async_delay_save(self, fn, delay):
        self.saves += 1
        self.data = fn()


class _Producer:
    def __init__(self, persons=(P,)):
        self.recs = {}
        self.last_eval_at = None
        self._persons = list(persons)

    def persons(self):
        return list(self._persons)

    def set(self, person, door, score, signals=None, hint="ep1", tv=1):
        self.recs[(person, door)] = {"score": score, "episode_hint": hint,
                                     "signals": dict(signals or IN), "table_version": tv,
                                     "groups_fired": []}

    def latest(self, person, door):
        return self.recs.get((person, door))

    def signals(self, person, door, now):
        rec = self.recs.get((person, door))
        return dict(rec["signals"]) if rec else {"in_car": "off", "phone_gps": "far",
                                                 "house_ble": "away"}


def _opts(**over):
    o = {"security_garage_entities": [DOOR_A, DOOR_B], "security_coordinator_enabled": True,
         "security_auto_open_persons": [P], "garage_manual_open_holdoff_min": 0,
         "garage_confirm_entities": [CONFIRM]}
    o.update(over)
    return o


def _profile(person=P, **fields):
    return {"person_profiles": {person: dict(fields)}}


def _local(d):
    return d.astimezone(TZ)


async def make(opts=None, store=None, sched_store=None, approach=None, door_a_area="garage_a",
               perimeter=(CAM_OUT, CAM_GAREA), producer=None, door_a="closed",
               door_b="closed"):
    opts = dict(opts if opts is not None else _opts())
    if approach is not None:
        opts["garage_approach_cameras"] = approach
    w = World(T0, opts, entry_type=const.ENTRY_TYPE_COORDINATOR_MANAGER)
    w.extra_entries.append(FakeEntry(
        {"entry_type": "room", "room_name": "ga", "area_id": "garage_a",
         "motion_sensors": [MOT_A], "presence_sensors": [PRES_A],
         "room_cameras": [CAM_ROOM]}, {}, entry_id="room_ga"))
    w.extra_entries.append(FakeEntry(
        {"entry_type": "room", "room_name": "gb", "area_id": "garage_b",
         "motion_sensors": [MOT_B], "presence_sensors": [PRES_B], "room_cameras": []},
        {}, entry_id="room_gb"))
    w.extra_entries.append(FakeEntry(
        {"entry_type": const.ENTRY_TYPE_INTEGRATION, "perimeter_cameras": list(perimeter)},
        {}, entry_id="integration"))
    nm = _NM()
    cal = DC.DecisionCalibrator(w.hass, store=_Store(), notify=lambda **k: None,
                                track_state=w.track_state, states_get=w.hass.states.get)
    await cal.async_load()
    prod = producer or _Producer()
    w.hass.data[const.DOMAIN] = {
        "coordinator_manager": SimpleNamespace(house_state="home_day"),
        "notification_manager": nm, "decision_calibrator": cal, "arrival_approach": prod,
    }
    ents = {
        DOOR_A: SimpleNamespace(platform="esphome", area_id=None, device_id="dev_a"),
        DOOR_B: SimpleNamespace(platform="esphome", area_id="garage_b", device_id="dev_b"),
        CAM_OUT: SimpleNamespace(platform="unifiprotect", area_id="front", device_id="dev_drive"),
        CAM_ROOM: SimpleNamespace(platform="unifiprotect", area_id="garage_a", device_id="dev_ga_cam"),
        CAM_TWIN: SimpleNamespace(platform="frigate", area_id=None, device_id="dev_ga_cam"),
        CAM_NOPERIM: SimpleNamespace(platform="unifiprotect", area_id="kitchen", device_id="dev_kitchen"),
        CAM_GAREA: SimpleNamespace(platform="frigate", area_id="garage_b", device_id="dev_gb_cam"),
    }
    devs = {"dev_a": SimpleNamespace(area_id=door_a_area), "dev_b": SimpleNamespace(area_id="garage_b"),
            "dev_drive": SimpleNamespace(area_id="front"), "dev_ga_cam": SimpleNamespace(area_id="garage_a"),
            "dev_kitchen": SimpleNamespace(area_id="kitchen"), "dev_gb_cam": SimpleNamespace(area_id="garage_b")}
    for eid, st in ((DOOR_A, door_a), (DOOR_B, door_b)):
        w.seed(eid, st, {"device_class": "garage", "friendly_name": eid.split(".")[1]}, LONG_AGO)
    for eid in (MOT_A, PRES_A, MOT_B, PRES_B, CONFIRM, VEH_OUT, VEH_ROOM):
        w.seed(eid, "off", {}, LONG_AGO)
    for p in (P, P2):
        w.seed(p, "not_home", {"source": f"device_tracker.{p.split('.')[1]}"}, LONG_AGO)
        w.seed(f"device_tracker.{p.split('.')[1]}", "not_home", {}, LONG_AGO)

    def _hook(domain, service, eid):
        if domain == "cover" and service == "close_cover":
            w.set_state(eid, "closing")
        if domain == "cover" and service == "open_cover":
            w.set_state(eid, "opening")

    w.call_hooks.append(_hook)
    sc = sec.SecurityCoordinator(w.hass, lock_entities=[], garage_entities=[DOOR_A, DOOR_B])
    sc.compliance_tracker = None
    timers = []

    def _ttc(hass, cb, hour=None, minute=None, second=None):
        rec = {"cb": cb, "hour": hour, "minute": minute, "second": second, "active": True}
        timers.append(rec)

        def _unsub():
            rec["active"] = False
        return _unsub

    st = store or _Store()
    ss = sched_store or _Store()
    ctrl = GA.GarageAutoController(
        w.hass, sc, now=w.clock, call_later=w.call_later, track_state=w.track_state,
        track_interval=lambda h, cb, d: (lambda: None),
        entity_registry=lambda: _Reg(ents), device_registry=lambda: _Reg(devs),
        camera_legs=lambda cams: ([], sorted({v for c in cams for v in LEGS.get(c, [])})),
        device_entities=lambda did: [],
        auto_open_store=st,
        camera_devices=lambda cams: {CAM_DEV[c] for c in cams if c in CAM_DEV},
        track_time_change=_ttc, schedule_store=ss, as_local=_local,
    )
    sc._garage_auto = ctrl
    w.hass.data[const.DOMAIN]["coordinator_manager"] = SimpleNamespace(
        house_state="home_day", coordinators={"security": sc})
    await ctrl.async_setup()
    return SimpleNamespace(w=w, sc=sc, ctrl=ctrl, ao=ctrl.auto_open, nm=nm, cal=cal,
                           prod=prod, store=st, sched=ss, timers=timers, ents=ents)


def opens(w):
    return [c[2] for c in w.calls if c[0] == "cover" and c[1] == "open_cover"]


def closes(w):
    return [c[2] for c in w.calls if c[0] == "cover" and c[1] == "close_cover"]


def graduate(r, t=0.6):
    d = r.cal._decisions["garage_open"]
    d.state = "graduated"
    d.threshold = t
    return d.table_version


async def ready(r, person=P, door=DOOR_A, score=0.7, signals=None, t=0.6, hint="ep1"):
    tv = graduate(r, t)
    await r.w.advance(BLACKOUT)
    r.prod.set(person, door, score, signals, hint=hint, tv=tv)
    return tv


async def consider(r, person=P, door=DOOR_A):
    out = await r.ao.async_consider(person, door)
    await settle()
    return out


def pages(r, location_prefix):
    return [p for p in r.nm.pages if str(p.get("location", "")).startswith(location_prefix)]


async def tick(r):
    await r.ctrl.async_tick()
    await settle()


# ====================================================================== B1


@pytest.mark.asyncio
async def test_exterior_vehicle_accepts_only_perimeter_cameras_outside_rooms_and_garages():
    """INV-C1: the open score sees ONLY exterior legs. A room's camera, its
    Frigate twin (same registry device), a non-perimeter camera and a
    perimeter camera inside a garage door's area are all dropped."""
    r = await make(approach={DOOR_A: [CAM_OUT, CAM_ROOM, CAM_TWIN, CAM_NOPERIM, CAM_GAREA]})
    inputs = r.ctrl.door_inputs(DOOR_A)
    assert inputs.exterior_vehicle == [VEH_OUT]
    assert inputs.rejected_cameras == {
        CAM_ROOM: "room_camera", CAM_TWIN: "room_camera",
        CAM_NOPERIM: "not_perimeter", CAM_GAREA: "garage_area",
    }
    # The room camera's leg stays GARAGE vehicle (close safety + entry).
    assert inputs.garage_vehicle == [VEH_ROOM]
    snap = r.ctrl.snapshot()
    assert snap["arrival_exterior_vehicle_sources"][DOOR_A] == [VEH_OUT]
    assert snap["garage_auto_rejected_approach_cameras"][DOOR_A][CAM_TWIN] == "room_camera"


@pytest.mark.asyncio
async def test_exterior_legs_resolve_for_a_door_without_an_area():
    """B1b: approach cameras are resolved OUTSIDE the room-area branch."""
    r = await make(approach={DOOR_A: [CAM_OUT]}, door_a_area=None)
    inputs = r.ctrl.door_inputs(DOOR_A)
    assert inputs.inputs == []  # no room found without an area
    assert inputs.exterior_vehicle == [VEH_OUT]


@pytest.mark.asyncio
async def test_no_approach_cameras_means_no_exterior_legs_and_no_rejections():
    r = await make()
    inputs = r.ctrl.door_inputs(DOOR_A)
    assert inputs.exterior_vehicle == [] and inputs.rejected_cameras == {}
    assert inputs.garage_vehicle == [VEH_ROOM]


@pytest.mark.asyncio
async def test_producer_default_vehicle_legs_read_exterior_only():
    """INV-C1 at the consumer: the producer's default leg source is the
    door's exterior list, never the garage (interior) list."""
    r = await make(approach={DOOR_A: [CAM_OUT]})
    legs = AA.ArrivalApproachProducer._default_vehicle_legs(
        SimpleNamespace(_hass=r.w.hass), DOOR_A)
    assert legs == [VEH_OUT]
    assert VEH_ROOM not in legs


@pytest.mark.asyncio
async def test_legacy_required_signal_pages_once_a_day_and_fails_closed():
    """B1e: a stored `camera_vehicle` requirement is unknown to the schema:
    the gate fails closed and the operator is paged once per local day."""
    r = await make(opts=_opts(garage_open_required_signals=["in_car", "camera_vehicle"]))
    assert not AA.gate(dict(IN), r.ao.required_signals())
    await tick(r)
    assert len(pages(r, "garage_auto:legacy_required")) == 1
    await tick(r)
    assert len(pages(r, "garage_auto:legacy_required")) == 1
    r2 = await make()
    await tick(r2)
    assert pages(r2, "garage_auto:legacy_required") == []


# ====================================================================== B2


@pytest.mark.asyncio
async def test_unbound_person_with_two_doors_cannot_auto_open_but_can_be_asked():
    """T6: unbound = every configured door for prompts; auto needs exactly
    one effective door."""
    r = await make()
    assert r.ao.effective_doors(P) == [DOOR_A, DOOR_B]
    await ready(r, score=0.95)
    # Above the open threshold: the auto attempt is blocked and the high
    # score falls through to the ask (the operator picks by answering).
    assert await consider(r) == "prompted"
    assert "multi_door_person" in r.ctrl.last_decision["blockers"]
    assert opens(r.w) == []
    assert len(pages(r, "garage_auto:prompt:")) == 1
    # Bound to one door: the same score opens.
    r2 = await make(opts=_opts(**_profile(garage_doors=[DOOR_A])))
    await ready(r2, score=0.95)
    assert await consider(r2) == "sent"


@pytest.mark.asyncio
async def test_bound_door_gates_auto_open_and_other_door_is_not_bound():
    r = await make(opts=_opts(**_profile(garage_doors=[DOOR_A])))
    assert r.ao.effective_doors(P) == [DOOR_A]
    await ready(r, door=DOOR_B)
    assert await consider(r, door=DOOR_B) != "sent"
    assert "door_not_bound" in r.ctrl.last_decision["blockers"]
    assert opens(r.w) == []
    r.prod.set(P, DOOR_A, 0.7, tv=r.cal.result("garage_open").table_version)
    assert await consider(r, door=DOOR_A) == "sent"
    assert opens(r.w) == [DOOR_A]
    assert r.ctrl.snapshot()["garage_auto_open_bindings"] == {P: [DOOR_A]}


@pytest.mark.asyncio
async def test_bound_door_no_longer_configured_binds_nothing():
    """INV-C4 fail-safe: a stale binding never widens to every door (the
    People form refuses to save it: people_garage_door_unknown)."""
    r = await make(opts=_opts(**_profile(garage_doors=["cover.gone"])))
    assert r.ao.effective_doors(P) == []
    await ready(r, score=0.95)
    assert await consider(r) != "sent" and opens(r.w) == []


@pytest.mark.asyncio
async def test_one_open_per_arrival_across_doors():
    """INV-C2: the ring key is (person, ring), not (person, door, ring): the
    second door of the same arrival is refused on every path."""
    r = await make(opts=_opts(**_profile(garage_doors=[DOOR_A])))
    await ready(r)
    assert await consider(r) == "sent"
    rec_b = {"score": 0.9, "episode_hint": "ep1", "signals": dict(IN)}
    key = r.ao.ring_key(P, rec_b)
    assert key == f"{P}|ep1"
    bl = r.ao.open_blockers(P, DOOR_B, "prompt_yes", rec_b, key=key)
    assert "episode_already_opened" in bl and "recent_open_person" in bl
    # The fail-safe for the other door inside the same ring: refused too.
    r.prod.set(P, DOOR_B, 0.2, hint="ep1")
    assert await r.ao.async_im_arriving(P, DOOR_B) == "blocked"
    assert opens(r.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_prompt_yes_uses_the_per_person_ring_key():
    """INV-C2 on the prompt path: a Yes for door A consumes the ring, so a
    second prompt for door B in the same ring cannot open."""
    r = await make()
    tv = graduate(r, 0.6)  # learned ask = 0.8 x 0.6 = 0.48
    await r.w.advance(BLACKOUT)
    r.prod.set(P, DOOR_A, 0.5, tv=tv)
    assert await consider(r, door=DOOR_A) == "prompted"
    assert await r.ao.async_handle_action(f"URA_GARAGE_ARRIVE|yes|{P}|{DOOR_A}") == "sent"
    assert opens(r.w) == [DOOR_A]
    r.prod.set(P, DOOR_B, 0.5, tv=tv)  # same hint ep1
    assert await consider(r, door=DOOR_B) is None  # key already in _opened
    assert opens(r.w) == [DOOR_A]
    rec_b = r.prod.latest(P, DOOR_B)
    assert "episode_already_opened" in r.ao.open_blockers(
        P, DOOR_B, "prompt_yes", rec_b, key=r.ao.ring_key(P, rec_b))


@pytest.mark.asyncio
async def test_fail_safe_inside_a_ring_consumes_the_ring_key():
    """INV-C2 on the fail-safe path: an "I'm arriving" open during ring ep1
    writes the (person, ring) key, so door B in the same ring is
    `episode_already_opened` (not only inside the per-person window)."""
    r = await make(opts=_opts(**_profile(garage_doors=[DOOR_A])))
    r.prod.set(P, DOOR_A, 0.1, hint="ep1")
    assert await r.ao.async_im_arriving(P) == "sent"
    rec_b = {"score": 0.1, "episode_hint": "ep1", "signals": dict(IN)}
    assert "episode_already_opened" in r.ao.open_blockers(
        P, DOOR_B, "prompt_yes", rec_b, key=r.ao.ring_key(P, rec_b))
    assert f"{P}|ep1" in r.ao._opened


@pytest.mark.asyncio
async def test_per_person_open_window_survives_a_restart():
    """INV-C2 across a restart: the uuid ring dies with the process; the
    persisted per-person last open blocks a second open for 900 s."""
    r = await make(opts=_opts(**_profile(garage_doors=[DOOR_A])))
    await ready(r)
    assert await consider(r) == "sent"
    assert r.store.data["last_open_person"][P] == r.w.now.isoformat()
    r2 = await make(opts=_opts(**_profile(garage_doors=[DOOR_B])), store=_Store(data=r.store.data))
    r2.w.now = r.w.now + timedelta(seconds=899)
    rec = {"score": 0.9, "episode_hint": "ep2", "signals": dict(IN)}
    assert "recent_open_person" in r2.ao.open_blockers(P, DOOR_B, "auto", rec, key=None)
    r2.w.now = r.w.now + timedelta(seconds=900)
    assert "recent_open_person" not in r2.ao.open_blockers(P, DOOR_B, "auto", rec, key=None)


@pytest.mark.asyncio
async def test_not_sent_open_does_not_stamp_the_person_window():
    r = await make(opts=_opts(**_profile(garage_doors=[DOOR_A])), door_a="open")
    await ready(r)
    assert await consider(r) != "sent"
    assert P not in r.ao._last_open_person


@pytest.mark.asyncio
async def test_im_arriving_with_two_bound_doors_asks_which_one():
    """T6 fail-safe: no door named + several bound doors = ONE message with
    a button per door; the tap opens that door; the other door is refused
    inside the per-person window."""
    r = await make(opts=_opts(**_profile(garage_doors=[DOOR_A, DOOR_B])))
    r.prod.set(P, DOOR_A, 0.1, hint=None)
    r.prod.set(P, DOOR_B, 0.1, hint=None)
    assert await r.ao.async_im_arriving(P) == "choose_door"
    await settle()
    choice = pages(r, "garage_auto:choose_door")
    assert len(choice) == 1
    assert [a["action"] for a in choice[0]["companion_actions"]] == [
        f"URA_GARAGE_ARRIVE|arriving|{P}|{DOOR_A}", f"URA_GARAGE_ARRIVE|arriving|{P}|{DOOR_B}"]
    assert opens(r.w) == []
    assert await r.ao.async_handle_action(f"URA_GARAGE_ARRIVE|arriving|{P}|{DOOR_B}") == "sent"
    assert opens(r.w) == [DOOR_B]
    assert await r.ao.async_handle_action(f"URA_GARAGE_ARRIVE|arriving|{P}|{DOOR_A}") == "blocked"
    assert "recent_open_person" in r.ctrl.last_decision["blockers"]
    assert opens(r.w) == [DOOR_B]


@pytest.mark.asyncio
async def test_im_arriving_single_bound_door_opens_it():
    r = await make(opts=_opts(**_profile(garage_doors=[DOOR_B])))
    r.prod.set(P, DOOR_B, 0.1)
    assert await r.ao.async_im_arriving(P) == "sent"
    assert opens(r.w) == [DOOR_B]


@pytest.mark.asyncio
async def test_resident_outside_allowlist_is_scored_counted_but_never_acted():
    """INV-C4 / T10: the producer scores every resident (P2 here); only
    the allowlist acts. P2's arrivals still feed the silent trip-wire."""
    r = await make(producer=_Producer(persons=(P, P2)))
    await ready(r, person=P2, score=0.99)
    assert await consider(r, person=P2) is None
    assert opens(r.w) == []
    assert "not_allowlisted" in r.ao.open_blockers(
        P2, DOOR_A, "auto", r.prod.latest(P2, DOOR_A), key=None)
    r.ao.note_home_edge(P2, r.w.now)
    r.ao.note_manual_open(DOOR_A, r.w.now + timedelta(seconds=10))
    assert len(r.ao._arrivals) == 1
    r2 = await make(producer=_Producer(persons=(P,)))
    r2.ao.note_home_edge(P2, r2.w.now)
    r2.ao.note_manual_open(DOOR_A, r2.w.now + timedelta(seconds=10))
    assert list(r2.ao._arrivals) == []


@pytest.mark.asyncio
async def test_lead_is_measured_from_door_open_to_first_entry_evidence():
    """B2f: lead_s = arrival_at - door_open_at, persisted and in the
    snapshot; positive = the door was open before the car."""
    r = await make(opts=_opts(**_profile(garage_doors=[DOOR_A])))
    await ready(r)
    assert await consider(r) == "sent"
    t_open = r.w.now + timedelta(seconds=8)
    r.w.now = t_open
    r.w.set_state(DOOR_A, "open")
    assert r.ao._lead_watch[DOOR_A]["door_open_at"] == t_open
    r.w.now = t_open + timedelta(seconds=32)
    r.w.set_state(CONFIRM, "on")
    assert DOOR_A not in r.ao._lead_watch
    assert list(r.ao._leads)[-1][:3] == (P, DOOR_A, 32.0)
    assert r.store.data["leads"][-1][2] == 32.0
    assert r.ao.last_open["lead_s"] == 32.0
    assert r.ctrl.snapshot()["garage_auto_open_leads"][-1][2] == 32.0


@pytest.mark.asyncio
async def test_lead_from_a_garage_vehicle_edge_without_a_confirm_entity():
    """B2f + C6d: with no confirm entity the interior (garage) vehicle leg
    is the entry evidence that ends the lead measurement."""
    r = await make(opts=_opts(garage_confirm_entities=[], **_profile(garage_doors=[DOOR_A])))
    await ready(r)
    assert await consider(r) == "sent"
    t0 = r.w.now
    r.w.now = t0 + timedelta(seconds=10)
    r.w.set_state(DOOR_A, "open")
    r.w.now = t0 + timedelta(seconds=25)
    r.w.set_state(VEH_ROOM, "on")
    assert list(r.ao._leads)[-1][:3] == (P, DOOR_A, 15.0)


@pytest.mark.asyncio
async def test_lead_from_home_edge_when_car_arrives_before_the_door_opens():
    """Negative lead: the person is home before the cover reports open."""
    r = await make(opts=_opts(**_profile(garage_doors=[DOOR_A])))
    await ready(r)
    assert await consider(r) == "sent"
    t0 = r.w.now
    r.w.now = t0 + timedelta(seconds=5)
    r.ao.note_home_edge(P, r.w.now)
    r.w.now = t0 + timedelta(seconds=12)
    r.w.set_state(DOOR_A, "open")
    assert list(r.ao._leads)[-1][:3] == (P, DOOR_A, -7.0)


@pytest.mark.asyncio
async def test_lead_tripwire_pages_below_60_percent_with_3_or_more_opens():
    r = await make()
    at = r.w.now.isoformat()
    r.ao._leads.extend([(P, DOOR_A, 10.0, at), (P, DOOR_A, -3.0, at), (P, DOOR_A, -8.0, at)])
    await tick(r)
    assert len(pages(r, "garage_auto:tripwire_lead")) == 1
    await tick(r)
    assert len(pages(r, "garage_auto:tripwire_lead")) == 1  # once per local day
    r2 = await make()
    r2.ao._leads.extend([(P, DOOR_A, 10.0, at), (P, DOOR_A, 0.0, at), (P, DOOR_A, 1.0, at),
                         (P, DOOR_A, -3.0, at), (P, DOOR_A, -8.0, at)])  # 3/5 = 60 %: not below
    await tick(r2)
    assert pages(r2, "garage_auto:tripwire_lead") == []
    r3 = await make()
    r3.ao._leads.extend([(P, DOOR_A, -10.0, at), (P, DOOR_A, -3.0, at)])  # only 2 opens
    await tick(r3)
    assert pages(r3, "garage_auto:tripwire_lead") == []


@pytest.mark.asyncio
async def test_lead_window_is_7_days():
    r = await make()
    old = (r.w.now - timedelta(days=7, seconds=1)).isoformat()
    new = (r.w.now - timedelta(days=6, hours=23)).isoformat()
    r.ao._leads.extend([(P, DOOR_A, -1.0, old), (P, DOOR_A, -1.0, old), (P, DOOR_A, 5.0, new)])
    n, share, per = r.ao.lead_share(r.w.now)
    assert (n, share) == (1, 1.0) and per == {P: 1.0}


# ====================================================================== I0


@pytest.mark.asyncio
async def test_accept_default_puts_the_decision_in_operator_accepted_now():
    r = await make()
    assert r.cal.result("garage_open").state == "training"
    assert r.cal.accept_default("garage_open", 0.8, r.w.now) is True
    res = r.cal.result("garage_open")
    assert res.state == "operator_accepted" and res.threshold == 0.8
    assert res.state in DC.ACTING_STATES
    assert r.ao.open_threshold(res) == 0.8
    assert r.ao.threshold_source(res) == "calibrator:operator_accepted"


@pytest.mark.asyncio
async def test_accept_default_rejects_bad_threshold_and_unknown_decision():
    r = await make()
    assert r.cal.accept_default("garage_open", 0.0, r.w.now) is False
    assert r.cal.accept_default("garage_open", 1.01, r.w.now) is False
    assert r.cal.accept_default("nope", 0.8, r.w.now) is False
    assert r.cal.result("garage_open").state == "training"


@pytest.mark.asyncio
async def test_operator_accepted_survives_a_ledger_hash_reset():
    """Interface note (training cycle): a schema change restarts the
    ledger but keeps the operator's operating point."""
    r = await make()
    assert r.cal.accept_default("garage_open", 0.8, r.w.now)
    spec = r.cal._decisions["garage_open"].spec
    changed = DC.DecisionSpec(**{**spec.__dict__, "score_fn_version": "arrival_nb_v99"})
    r.cal.register(changed, r.w.now)
    res = r.cal.result("garage_open")
    assert res.state == "operator_accepted" and res.threshold == 0.8


@pytest.mark.asyncio
async def test_operator_min_confidence_override_wins_and_is_named():
    r = await make(opts=_opts(garage_open_min_confidence=0.55))
    r.cal.accept_default("garage_open", 0.8, r.w.now)
    res = r.cal.result("garage_open")
    assert r.ao.open_threshold(res) == 0.55
    assert r.ao.threshold_source(res) == "operator_min_confidence"
    assert r.ctrl.snapshot()["garage_auto_open_threshold_source"] == "operator_min_confidence"


@pytest.mark.asyncio
async def test_auto_open_acts_at_the_default_threshold_after_turn_on():
    """T12 end to end: turn-on (accept_default 0.80) + a 0.80 score opens;
    0.79 does not. Boot never accepts on its own (state stays training)."""
    r = await make(opts=_opts(**_profile(garage_doors=[DOOR_A])))
    assert r.cal.result("garage_open").state == "training"
    r.cal.accept_default("garage_open", const.GARAGE_OPEN_DEFAULT_THRESHOLD, r.w.now)
    await r.w.advance(BLACKOUT)
    tv = r.cal.result("garage_open").table_version
    r.prod.set(P, DOOR_A, 0.79, tv=tv)
    assert await consider(r) != "sent"
    r.prod.set(P, DOOR_A, 0.80, tv=tv, hint="ep2")
    assert await consider(r) == "sent"
    assert opens(r.w) == [DOOR_A]


def test_default_threshold_is_the_access_graduation_confidence():
    assert const.GARAGE_OPEN_DEFAULT_THRESHOLD == 0.80
    assert const.GARAGE_OPEN_DEFAULT_THRESHOLD == const.GRAD_CONFIDENCE_ACCESS


# ====================================================================== B3


def test_parse_shut_by_boundaries():
    f = GA.parse_shut_by
    assert f("22:00") == dt_time(22, 0)
    assert f("22:00:30") == dt_time(22, 0, 30)
    assert f("7:5") == dt_time(7, 5)
    assert f("") is None and f(None) is None and f("   ") is None
    assert f("24:00") is None and f("22:60") is None and f("22") is None and f("a:b") is None


@pytest.mark.asyncio
async def test_shut_by_arms_a_local_daily_timer_and_rearms_on_change():
    r = await make(opts=_opts(garage_shut_by_time="22:00"))
    assert [(t["hour"], t["minute"], t["second"]) for t in r.timers if t["active"]] == [(22, 0, 0)]
    await tick(r)
    assert len(r.timers) == 1  # unchanged knob: no re-arm
    r.w.cm_entry.options["garage_shut_by_time"] = "21:30"
    await tick(r)
    assert [(t["hour"], t["minute"]) for t in r.timers if t["active"]] == [(21, 30)]
    assert r.timers[0]["active"] is False
    r.w.cm_entry.options["garage_shut_by_time"] = ""
    await tick(r)
    assert [t for t in r.timers if t["active"]] == []
    assert r.ctrl.snapshot()["garage_shut_by_time"] is None


@pytest.mark.asyncio
async def test_blank_shut_by_arms_nothing():
    r = await make()
    assert r.timers == []
    await tick(r)
    assert r.timers == [] and closes(r.w) == []


async def _fire(r):
    """The daily timer firing (the knob is set to 17:30 in these tests so
    the setup catch-up never runs it first; the fire itself is manual)."""
    r.ctrl._on_schedule_cb(r.w.now)
    await settle()


@pytest.mark.asyncio
async def test_schedule_closes_open_doors_once_per_day_without_alerting():
    """INV-C3: request_close(D, "schedule"), alert=False; closed doors are
    untouched; a second fire the same local day does nothing."""
    r = await make(opts=_opts(garage_shut_by_time="17:30"), door_a="open")
    await _fire(r)
    assert closes(r.w) == [DOOR_A]
    assert r.ctrl.last_decision["reason"] == "schedule"
    # alert=False: no failure / ask page (the plain "closing because" notice
    # every closer sends is not an alert).
    assert pages(r, "garage_auto:schedule") == []
    assert [p for p in r.nm.pages if p["hazard_type"] != "garage_auto_close"] == []
    assert "daily close time" in r.nm.pages[0]["message"]
    assert r.sched.data["last_run_local_date"] == "2026-12-20"
    r.w.set_state(DOOR_A, "closed")
    r.w.set_state(DOOR_B, "open")
    await _fire(r)
    assert closes(r.w) == [DOOR_A]
    assert r.ctrl.snapshot()["garage_shut_by_last_run"] == "2026-12-20"


@pytest.mark.asyncio
async def test_schedule_never_recloses_a_door_opened_after_the_run():
    """T3: close at the time; a later manual open stays open (no curfew).
    Auto-close is off so the only closer in play is the schedule."""
    r = await make(opts=_opts(garage_shut_by_time="17:30", garage_auto_close_enabled=False),
                   door_a="open")
    await _fire(r)
    assert closes(r.w) == [DOOR_A]
    r.w.set_state(DOOR_A, "closed")
    await r.w.advance(600)
    r.w.set_state(DOOR_A, "open")  # 17:10 manual open
    for _ in range(10):
        await r.w.advance(300)
        await tick(r)
    assert closes(r.w) == [DOOR_A]
    assert r.ctrl.snapshot()["garage_shut_by_pending"] == []


@pytest.mark.asyncio
async def test_schedule_blocked_retries_and_alerts_once_after_15_min():
    """A blocked close (INV-G3 holds: occupied) retries on the tick and
    alerts ONCE per door per day after 15 min, with a Close button; the
    close goes out when the blocker clears (auto-close off: the schedule
    is the only closer)."""
    r = await make(opts=_opts(garage_shut_by_time="17:30", garage_auto_close_enabled=False),
                   door_a="open")
    r.w.set_state(PRES_A, "on")
    await _fire(r)
    assert closes(r.w) == []
    assert r.ctrl.snapshot()["garage_shut_by_pending"] == [DOOR_A]
    await r.w.advance(14 * 60 + 59)
    await tick(r)
    assert pages(r, "garage_auto:schedule:") == []
    await r.w.advance(1)
    await tick(r)
    alerts = pages(r, "garage_auto:schedule:")
    assert len(alerts) == 1
    assert alerts[0]["companion_actions"] == [
        {"action": f"URA_GARAGE_CLOSE|{DOOR_A}", "title": "Close"}]
    assert "occupied" in alerts[0]["message"]
    await r.w.advance(600)
    await tick(r)
    assert len(pages(r, "garage_auto:schedule:")) == 1
    assert r.sched.data["alerted_local_date"][DOOR_A] == "2026-12-20"
    r.w.set_state(PRES_A, "off")
    await r.w.advance(119)
    await tick(r)
    assert closes(r.w) == []  # recent: GARAGE_CLOSE_CLEAR_S (120 s) still holds
    await r.w.advance(1)
    await tick(r)
    assert closes(r.w) == [DOOR_A]
    assert r.ctrl.last_decision["reason"] == "schedule"
    assert r.ctrl.snapshot()["garage_shut_by_pending"] == []


@pytest.mark.asyncio
async def test_schedule_pending_ends_when_the_door_is_closed_by_hand():
    """A blocked scheduled close stops retrying once the door is seen
    closed; a re-open inside the window is NOT re-closed (T3)."""
    r = await make(opts=_opts(garage_shut_by_time="17:30", garage_auto_close_enabled=False),
                   door_a="open")
    r.w.set_state(PRES_A, "on")
    await _fire(r)
    assert r.ctrl.snapshot()["garage_shut_by_pending"] == [DOOR_A]
    r.w.set_state(DOOR_A, "closed")  # the resident closes it by hand
    await r.w.advance(60)
    await tick(r)
    assert r.ctrl.snapshot()["garage_shut_by_pending"] == []
    # A hand-closed door is DONE, not a refusal: no alert, no decision row.
    assert pages(r, "garage_auto:schedule:") == []
    assert r.ctrl.last_decision.get("outcome") == "blocked"  # the fire-time row
    r.w.set_state(DOOR_A, "open")
    r.w.set_state(PRES_A, "off")
    await r.w.advance(600)
    await tick(r)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_schedule_retry_window_ends_after_60_min():
    r = await make(opts=_opts(garage_shut_by_time="17:30", garage_auto_close_enabled=False),
                   door_a="open")
    r.w.set_state(PRES_A, "on")
    await _fire(r)
    await r.w.advance(59 * 60 + 30)
    await tick(r)
    assert r.ctrl.snapshot()["garage_shut_by_pending"] == [DOOR_A]
    await r.w.advance(30)
    await tick(r)
    assert r.ctrl.snapshot()["garage_shut_by_pending"] == []
    r.w.set_state(PRES_A, "off")
    await r.w.advance(300)
    await tick(r)
    assert closes(r.w) == []  # stopped for the day


@pytest.mark.asyncio
async def test_schedule_runs_with_auto_close_switch_off_and_respects_holdoff():
    """T4: independent of the auto-close switch; still behind INV-G3 (the
    manual-open hold-off blocks it like any other closer)."""
    r = await make(opts=_opts(garage_shut_by_time="17:30", garage_auto_close_enabled=False),
                   door_a="open")
    assert r.ctrl.auto_close_enabled() is False
    await _fire(r)
    assert closes(r.w) == [DOOR_A]
    r2 = await make(opts=_opts(garage_shut_by_time="17:30", garage_auto_close_enabled=False,
                               garage_manual_open_holdoff_min=10))
    r2.w.set_state(DOOR_A, "opening")
    r2.w.set_state(DOOR_A, "open")  # manual open at T0 -> 10 min hold-off
    await _fire(r2)
    assert closes(r2.w) == [] and r2.ctrl.snapshot()["garage_shut_by_pending"] == [DOOR_A]
    await r2.w.advance(600)
    await tick(r2)
    assert closes(r2.w) == [DOOR_A]


@pytest.mark.asyncio
async def test_schedule_restart_catch_up_inside_the_window_only():
    """A restart between the time and +60 min with no run today runs once;
    a run already recorded for today, or a restart past the window, does
    nothing."""
    r = await make(opts=_opts(garage_shut_by_time="16:40"), door_a="open")  # T0 = 17:00
    assert closes(r.w) == [DOOR_A] and r.sched.data["last_run_local_date"] == "2026-12-20"
    r2 = await make(opts=_opts(garage_shut_by_time="16:40"), door_a="open",
                    sched_store=_Store(data={"last_run_local_date": "2026-12-20"}))
    assert closes(r2.w) == []
    r3 = await make(opts=_opts(garage_shut_by_time="15:59"), door_a="open")  # 61 min ago
    assert closes(r3.w) == []
    r4 = await make(opts=_opts(garage_shut_by_time="17:30"), door_a="open")  # later today
    assert closes(r4.w) == []


@pytest.mark.asyncio
async def test_schedule_store_failure_turns_the_schedule_off():
    r = await make(opts=_opts(garage_shut_by_time="17:30", garage_auto_close_enabled=False),
                   door_a="open", sched_store=_Store(fail_load=True))
    assert r.timers == []
    await _fire(r)
    await tick(r)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_schedule_silent_tripwire_pages_once_when_the_timer_never_fires():
    r = await make(opts=_opts(garage_shut_by_time="17:00"))
    await r.w.advance(29)
    await tick(r)
    assert pages(r, "garage_auto:schedule_silent") == []
    await r.w.advance(1)  # knob + GARAGE_AUTO_TICK_S (30 s)
    await tick(r)
    assert len(pages(r, "garage_auto:schedule_silent")) == 1
    await r.w.advance(600)
    await tick(r)
    assert len(pages(r, "garage_auto:schedule_silent")) == 1
    r2 = await make(opts=_opts(garage_shut_by_time="17:00"))
    await _fire(r2)
    await r2.w.advance(60)
    await tick(r2)
    assert pages(r2, "garage_auto:schedule_silent") == []


@pytest.mark.asyncio
async def test_schedule_teardown_cancels_the_timer():
    r = await make(opts=_opts(garage_shut_by_time="17:00"))
    await r.ctrl.async_teardown()
    assert [t for t in r.timers if t["active"]] == []


# ------------------------------------------------------------ time entity


def test_shut_by_time_entity_writes_the_option_and_blank_clears():
    tm = load("time")
    writes = []
    entry = SimpleNamespace(data={"entry_type": const.ENTRY_TYPE_COORDINATOR_MANAGER},
                            options={"garage_shut_by_time": "22:00"})
    hass = SimpleNamespace(config_entries=SimpleNamespace(
        async_update_entry=lambda e, options=None, **k: writes.append(options)))
    ent = tm.GarageShutByTimeEntity(hass, entry)
    assert ent.native_value == dt_time(22, 0)
    ent.async_write_ha_state = lambda: None
    import asyncio
    asyncio.get_event_loop().run_until_complete(ent.async_set_value(dt_time(21, 15)))
    assert writes[-1]["garage_shut_by_time"] == "21:15"
    asyncio.get_event_loop().run_until_complete(ent.async_set_value(None))
    assert writes[-1]["garage_shut_by_time"] == ""
    assert ent.unique_id == "universal_room_automation_garage_shut_by_time"


def test_shut_by_option_is_reload_suppressed_and_approach_cameras_is_not():
    init = load("__init__")
    assert "garage_shut_by_time" in init.OPTIONS_RELOAD_SUPPRESS_KEYS
    assert "garage_shut_by_time" in init._NO_LIVE_ATTR_KEYS
    assert "garage_approach_cameras" not in init.OPTIONS_RELOAD_SUPPRESS_KEYS


# ================================================================ profiles


def test_profile_garage_list_keys_round_trip_and_clear():
    stored = {"garage_doors": [DOOR_A], "car_bluetooth": ["BMW"]}
    merged = PP.merge_profile_save(stored, {
        "garage_doors": [DOOR_B, DOOR_B, " "], "in_car_entities": ["sensor.bt"],
        "car_bluetooth": [], "phone_trackers": ["device_tracker.jaya_iphone"],
    })
    assert PP.garage_doors(merged) == [DOOR_B]
    assert PP.in_car_entities(merged) == ["sensor.bt"]
    assert PP.car_bluetooth(merged) == [] and "car_bluetooth" not in merged
    assert PP.phone_trackers(merged) == ["device_tracker.jaya_iphone"]
    assert PP.phone_trackers({"phone_trackers": ["sensor.not_a_tracker"]}) == []


def test_validate_profile_rejects_an_unknown_bound_door_only_when_covers_known():
    prof = {"garage_doors": ["cover.gone"]}
    assert PP.validate_profile(prof, garage_covers=[DOOR_A]) == "people_garage_door_unknown"
    assert PP.validate_profile(prof) is None
    assert PP.validate_profile({"garage_doors": [DOOR_A]}, garage_covers=[DOOR_A]) is None


# ============================================================ security form


def _step():
    cf = load("config_flow")
    for name in dir(cf):
        obj = getattr(cf, name)
        if isinstance(obj, type) and hasattr(obj, "async_step_coordinator_security"):
            return obj
    raise AssertionError("no options flow")


class _Cal:
    def __init__(self, ok=True):
        self.calls = []
        self.ok = ok

    def accept_default(self, did, t, now):
        self.calls.append((did, t))
        return self.ok


def _fake(options=None, cal=None):
    current = dict(options or {})
    return SimpleNamespace(
        _config_entry=SimpleNamespace(options=dict(current)),
        _get_current=lambda k, d=None: current.get(k, d),
        hass=SimpleNamespace(data={const.DOMAIN: {"decision_calibrator": cal}} if cal else {},
                             states=SimpleNamespace(get=lambda e: None)),
        async_create_entry=lambda title, data: {"type": "create_entry", "data": data},
        async_show_form=lambda step_id, data_schema, errors=None, description_placeholders=None: {
            "type": "form", "errors": errors, "schema": data_schema},
    )


@pytest.mark.asyncio
async def test_security_form_turn_on_accepts_default_and_records_the_opt_in():
    cls = _step()
    cal = _Cal()
    res = await cls.async_step_coordinator_security(_fake(cal=cal), {
        "security_garage_entities": [DOOR_A], "garage_auto_open_turn_on": True,
    })
    assert res["type"] == "create_entry"
    assert cal.calls == [("garage_open", 0.80)]
    assert "garage_auto_open_turn_on" not in res["data"]
    datetime.fromisoformat(res["data"]["garage_auto_open_accepted_at"])
    # Unticked: nothing happens, nothing stored.
    cal2 = _Cal()
    res2 = await cls.async_step_coordinator_security(_fake(cal=cal2), {
        "security_garage_entities": [DOOR_A],
    })
    assert cal2.calls == [] and "garage_auto_open_accepted_at" not in res2["data"]
    # Accept refused: error, no save.
    res3 = await cls.async_step_coordinator_security(_fake(cal=_Cal(ok=False)), {
        "garage_auto_open_turn_on": True,
    })
    assert res3["type"] == "form"
    assert res3["errors"] == {"garage_auto_open_turn_on": "garage_turn_on_failed"}


@pytest.mark.asyncio
async def test_security_form_shut_by_time_keeps_clears_and_offers_no_legacy_signal():
    cls = _step()
    stored = {"garage_shut_by_time": "22:00:00",
              "garage_open_required_signals": ["in_car", "camera_vehicle"]}
    form = await cls.async_step_coordinator_security(_fake(stored), None)
    keys = [str(k) for k in form["schema"].schema]
    assert {"garage_shut_by_time", "garage_shut_by_clear", "garage_auto_open_turn_on"} <= set(keys)
    sel = next(v for k, v in form["schema"].schema.items() if str(k) == "garage_open_required_signals")
    opts = sel.serialize()["selector"]["select"]["options"]
    assert "camera_vehicle" not in opts and "exterior_vehicle" in opts
    default = next(k for k in form["schema"].schema if str(k) == "garage_open_required_signals").default()
    assert default == ["in_car"]
    # Untouched time keeps the stored value; the legacy name is stripped.
    res = await cls.async_step_coordinator_security(
        _fake(stored), {"garage_open_required_signals": ["in_car", "camera_vehicle"]})
    assert res["data"]["garage_shut_by_time"] == "22:00:00"
    assert res["data"]["garage_open_required_signals"] == ["in_car"]
    # The clear toggle blanks it; the toggle itself is not stored.
    res = await cls.async_step_coordinator_security(_fake(stored), {"garage_shut_by_clear": True})
    assert res["data"]["garage_shut_by_time"] == "" and "garage_shut_by_clear" not in res["data"]
    res = await cls.async_step_coordinator_security(_fake(stored), {"garage_shut_by_time": "21:15:00"})
    assert res["data"]["garage_shut_by_time"] == "21:15:00"


@pytest.mark.asyncio
async def test_garage_cameras_step_is_one_field_per_door_keyed_by_name():
    cls = _step()
    states = {DOOR_A: SimpleNamespace(attributes={"friendly_name": "Garage A"}),
              DOOR_B: SimpleNamespace(attributes={"friendly_name": "Garage A"})}
    fake = _fake({"security_garage_entities": [DOOR_A, DOOR_B],
                  "garage_approach_cameras": {DOOR_A: [CAM_OUT]}})
    fake.hass.states = SimpleNamespace(get=states.get)
    form = await cls.async_step_coordinator_security_garage(fake, None)
    keys = [str(k) for k in form["schema"].schema]
    assert keys == ["Garage A", "Garage A (2)"]
    res = await cls.async_step_coordinator_security_garage(
        fake, {"Garage A": [], "Garage A (2)": [CAM_OUT, CAM_GAREA]})
    assert res["data"]["garage_approach_cameras"] == {DOOR_B: [CAM_OUT, CAM_GAREA]}
    assert "coordinator_security_garage" in load("config_flow")._COORDINATOR_MENU_STEPS["security"]
