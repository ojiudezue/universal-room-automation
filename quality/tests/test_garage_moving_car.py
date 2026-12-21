"""GARAGE-ARRIVE-DEPART-AUTO-1 car-count build (PLANNING_garage_car_count.md
rev 2 + §5a + Build corrections).

Drives the REAL GarageAutoController + AutoOpenController on the lockout World
harness with fake entity / device REGISTRIES carrying Frigate camera and
object-count entries shaped like the host's (unique_id
``<entry>:sensor_object_count:<cam>_car``; a Frigate ZONE's counts on its own
device). Assertions are on recorded ``cover.*`` calls, the pending binding and
the snapshot. Boundaries are literals (30 s gone hold, 60 s departure delay,
120 s moving-car cap, 600 s manual hold-off), never the imported constants.

Bug classes guarded: #53 (each wire-in drill-anchored), #62 (no source greps),
suppression-needs-a-discharge (the car binding's deadline), INV-CC (a count
change never opens; never closes while a person or a moving car is present).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from _lockout_harness import TZ, FakeEntry, World, load, settle

const = load("const")
sec = load("domain_coordinators.security")
GA = load("domain_coordinators.security_garage_auto")
GCC = load("garage_car_cameras")

DOOR = "cover.konnected_f0f5bd523b00_garage_door"
MOT = "binary_sensor.garage_a_motion"
PRES = "binary_sensor.garage_a_presence"
CAM_IN = "camera.inside_bay"            # in-garage Frigate camera
CAR_T = "sensor.inside_bay_car_count"
CAR_A = "sensor.inside_bay_car_active"
PER_T = "sensor.inside_bay_person_count"
CAM_OUT = "camera.drive_f2"             # outside Frigate camera, same area
OUT_CAR_T = "sensor.drive_f2_car_count"
PROTECT_OUT = "camera.drive_protect"    # Protect leg of the outside camera
ZONE_CAR_T = "sensor.zone_car_count"    # a Frigate ZONE (own device)
PROT_VEH = "binary_sensor.inside_bay_vehicle_detected"  # Protect leg
FRIG_VEH = "binary_sensor.inside_bay_car_occupancy"     # same family as the car camera
PROT_SW = "switch.inside_bay_detections_vehicle"          # Protect vehicle detection


class _Twins:
    """CameraTwinHealth read surface: in_map / group_for / device_lost."""

    def __init__(self):
        self.lost: dict[str, datetime] = {}  # device -> LOST from
        self.groups = {"dev_in": frozenset({"dev_in", "dev_prot_in"}),
                       "dev_prot_in": frozenset({"dev_in", "dev_prot_in"})}

    def in_map(self, dev):
        return dev in self.groups

    def group_for(self, dev):
        return self.groups.get(dev, frozenset({dev}))

    def device_lost(self, dev, now=None):
        return dev in self.lost and now is not None and now >= self.lost[dev]
P = "person.resident"
SRC = "device_tracker.resident_phone"
T0 = datetime(2026, 12, 21, 10, 0, 0, tzinfo=TZ)
LONG_AGO = T0 - timedelta(hours=2)


def _ent(eid, platform, uid, dev, area=None, tkey=None):
    return SimpleNamespace(entity_id=eid, platform=platform, unique_id=uid,
                           device_id=dev, area_id=area, disabled_by=None,
                           domain=eid.split(".", 1)[0], translation_key=tkey)


class _Reg:
    def __init__(self, entries):
        self._e = entries
        self.entities = entries

    def async_get(self, key):
        return self._e.get(key)


class _NM:
    def __init__(self):
        self.pages = []

    async def async_notify(self, **kw):
        self.pages.append(kw)
        return True


def _opts(**over):
    o = {"security_garage_entities": [DOOR], "security_coordinator_enabled": True}
    o.update(over)
    return o


def _registry(outside=False, inside=True):
    ents = {DOOR: _ent(DOOR, "esphome", "door", "dev_door")}
    if inside:
        ents.update({
            CAM_IN: _ent(CAM_IN, "frigate", "f2:camera:bay", "dev_in"),
            CAR_T: _ent(CAR_T, "frigate", "f2:sensor_object_count:bay_car", "dev_in"),
            CAR_A: _ent(CAR_A, "frigate", "f2:sensor_active_object_count:bay_car", "dev_in"),
            PER_T: _ent(PER_T, "frigate", "f2:sensor_object_count:bay_person", "dev_in"),
        })
    ents[PROT_VEH] = _ent(PROT_VEH, "unifiprotect", "mac_vehicle", "dev_prot_in",
                          tkey="vehicle_detected")
    ents[FRIG_VEH] = _ent(FRIG_VEH, "frigate", "f2:occupancy:bay_car", "dev_prot_in",
                          tkey="vehicle_detected")  # wrong platform: never a twin leg
    ents[PROT_SW] = _ent(PROT_SW, "unifiprotect", "mac_smart_vehicle", "dev_prot_in",
                         tkey="detections_vehicle")
    ents[ZONE_CAR_T] = _ent(ZONE_CAR_T, "frigate", "f2:sensor_object_count:bay_car",
                            "dev_zone")
    if outside:
        ents.update({
            CAM_OUT: _ent(CAM_OUT, "frigate", "f2:camera:drive", "dev_out"),
            OUT_CAR_T: _ent(OUT_CAR_T, "frigate", "f2:sensor_object_count:drive_car",
                            "dev_out"),
            "sensor.drive_f2_person_count": _ent(
                "sensor.drive_f2_person_count", "frigate",
                "f2:sensor_object_count:drive_person", "dev_out"),
            PROTECT_OUT: _ent(PROTECT_OUT, "unifiprotect", "abc_cam", "dev_protect"),
        })
    devs = {d: SimpleNamespace(area_id="garage_a")
            for d in ("dev_door", "dev_in", "dev_out", "dev_protect", "dev_zone",
                      "dev_prot_in")}
    return ents, devs


# The sibling matching of the real _default_camera_devices (Protect + Frigate
# twin = one physical camera). The resolver's own matching is tested in its
# files; here it is the seam the derivation must route through.
_SIBLINGS = {PROTECT_OUT: {"dev_protect", "dev_out"}, CAM_OUT: {"dev_out", "dev_protect"},
             CAM_IN: {"dev_in"}}


async def make(*, opts=None, outside=False, inside=True, car_total="1", person="home",
               door="closed", camera_devices=None, cross=None, twins=None):
    w = World(T0, opts if opts is not None else _opts(),
              entry_type=const.ENTRY_TYPE_COORDINATOR_MANAGER)
    w.extra_entries.append(FakeEntry(
        {"entry_type": "room", "room_name": "ga", "area_id": "garage_a",
         "motion_sensors": [MOT], "presence_sensors": [PRES], "room_cameras": []},
        {}, entry_id="room_ga"))
    nm = _NM()
    w.hass.data[const.DOMAIN] = {
        "coordinator_manager": SimpleNamespace(house_state="home_day"),
        "notification_manager": nm,
    }
    ents, devs = _registry(outside, inside)
    er, dr = _Reg(ents), _Reg(devs)
    w.seed(DOOR, door, {"device_class": "garage"}, LONG_AGO)
    for eid in (MOT, PRES):
        w.seed(eid, "off", {}, LONG_AGO)
    w.seed(CAR_T, car_total, {}, LONG_AGO)
    w.seed(CAR_A, "0", {}, LONG_AGO)
    w.seed(PER_T, "0", {}, LONG_AGO)
    if cross is not None:
        w.seed(PROT_VEH, cross, {}, LONG_AGO)
        w.seed(PROT_SW, "on", {}, LONG_AGO)
        w.hass.data[const.DOMAIN]["camera_twin_health"] = twins or _Twins()
    w.seed(SRC, person, {}, LONG_AGO)
    w.seed(P, person, {"source": SRC}, LONG_AGO)

    def _close_hook(domain, service, eid):
        if domain == "cover" and service == "close_cover":
            w.set_state(eid, "closing")

    w.call_hooks.append(_close_hook)
    sc = sec.SecurityCoordinator(w.hass, lock_entities=[], garage_entities=[DOOR])
    sc.compliance_tracker = None
    ctrl = GA.GarageAutoController(
        w.hass, sc, now=w.clock, call_later=w.call_later,
        track_state=w.track_state, track_interval=lambda h, cb, d: (lambda: None),
        entity_registry=lambda: er, device_registry=lambda: dr,
        camera_legs=lambda cams_: ([], []),
        device_entities=lambda did: [e for e in ents.values() if e.device_id == did],
        camera_devices=camera_devices or (
            lambda cams: set().union(*(_SIBLINGS.get(c, set()) for c in cams))
            if cams else set()),
    )
    sc._garage_auto = ctrl
    await ctrl.async_setup()
    return SimpleNamespace(w=w, sc=sc, ctrl=ctrl, nm=nm, ao=ctrl.auto_open)


def closes(w):
    return [c[2] for c in w.calls if c[0] == "cover" and c[1] == "close_cover"]


def opens(w):
    return [c[2] for c in w.calls if c[0] == "cover" and c[1] == "open_cover"]


async def at(r, seconds):
    target = T0 + timedelta(seconds=seconds)
    await r.w.advance((target - r.w.now).total_seconds())
    await r.ctrl.async_tick()
    await settle()


def open_door(r):
    r.w.set_state(DOOR, "opening")
    r.w.set_state(DOOR, "open")


async def drive_out(r, *, person_at=None, remaining="1"):
    """Manual open at T0 (another car parked: total baseline 2); the car moves
    at +20, is gone from the counts at +40 (total 1, active 0)."""
    r.w.set_state(CAR_T, "2")  # pre-open, door closed: no episode yet
    open_door(r)
    await at(r, 20)
    r.w.set_state(CAR_A, "1")
    if person_at is not None:
        await at(r, person_at)
        r.w.set_state(PER_T, "1")
        await at(r, person_at + 5)
        r.w.set_state(PER_T, "0")
    await at(r, 40)
    r.w.set_state(CAR_T, remaining)
    r.w.set_state(CAR_A, "0")


# ------------------------------------------------------------ §5a derivation


@pytest.mark.asyncio
async def test_derives_the_one_in_garage_camera_and_skips_the_zone():
    r = await make()
    src = r.ctrl.door_inputs(DOOR).car
    assert (src.cameras, src.source) == ([CAM_IN], "derived")
    assert src.car_total == [CAR_T]
    assert src.car_active == [CAR_A]
    assert src.person_total == [PER_T]
    snap = r.ctrl.snapshot()["garage_auto_car_sources"][DOOR]
    assert snap == {"cameras": [CAM_IN], "source": "derived", "health": []}


@pytest.mark.asyncio
async def test_two_cameras_without_approach_designation_is_no_signal():
    r = await make(outside=True)
    src = r.ctrl.door_inputs(DOOR).car
    assert src.cameras == [] and src.source == "none"
    assert src.health and "approach camera" in src.health[0]


@pytest.mark.asyncio
async def test_protect_approach_designation_drops_its_frigate_twin_by_device():
    """R-MEDIUM-1: the operator designates the PROTECT leg; the Frigate twin
    of the same physical camera is removed through sibling matching."""
    r = await make(outside=True, opts=_opts(
        garage_approach_cameras={DOOR: [PROTECT_OUT]}))
    src = r.ctrl.door_inputs(DOOR).car
    assert (src.cameras, src.source) == ([CAM_IN], "derived")


@pytest.mark.asyncio
async def test_override_is_used_verbatim():
    r = await make(outside=True, opts=_opts(garage_car_cameras={DOOR: [CAM_OUT]}))
    src = r.ctrl.door_inputs(DOOR).car
    assert (src.cameras, src.source) == ([CAM_OUT], "explicit")
    assert src.car_total == [OUT_CAR_T]


@pytest.mark.asyncio
async def test_car_camera_is_never_an_approach_leg():
    """INV-C1: an approach designation of the in-garage car camera itself
    is dropped (car_camera)."""
    r = await make(opts=_opts(garage_car_cameras={DOOR: [CAM_IN]},
                              garage_approach_cameras={DOOR: [CAM_IN]}))
    assert r.ctrl.door_inputs(DOOR).rejected_cameras == {CAM_IN: "car_camera"}


def test_pure_derivation_ignores_non_frigate_camera_and_other_area():
    ents, _ = _registry(outside=True)
    get = ents.get
    res = GCC.derive_car_cameras(
        door_area="garage_a", override=None, approach_designated=True,
        approach_devices={"dev_out", "dev_protect"}, all_entities=list(ents.values()),
        entity=get, device_entities=lambda d: [e for e in ents.values() if e.device_id == d],
        area_of=lambda eid: "garage_a" if eid != CAM_IN else "kitchen",
    )
    assert res.cameras == [] and res.source == "none"


# --------------------------------------------- D2: one car out, one parked


@pytest.mark.asyncio
async def test_manual_open_one_car_out_other_parked_no_person_closes():
    """Build correction 1, common case: manual open (10 min hold-off), one
    car drives out, another stays parked, no person on the car camera."""
    r = await make()
    await drive_out(r)
    await at(r, 99)  # gone at +40 (hold to +70); due = gone + 60 = +100
    assert closes(r.w) == []
    await at(r, 100)
    assert closes(r.w) == [DOOR]
    assert r.ctrl.last_decision["reason"] == "departure"
    assert r.ctrl.last_decision["sources"] == ["car"]
    assert opens(r.w) == []


@pytest.mark.asyncio
async def test_same_case_with_person_on_the_car_camera_does_not_close():
    r = await make(opts=_opts(garage_empty_close_min=60))
    await drive_out(r, person_at=25)
    await at(r, 1000)
    assert closes(r.w) == []
    assert r.ctrl._depart_pending == {}


@pytest.mark.asyncio
async def test_person_in_the_tail_after_gone_blocks_the_waiver():
    """The person window runs through gone + 30 s."""
    r = await make(opts=_opts(garage_empty_close_min=60))
    await drive_out(r)
    await at(r, 69)  # 29 s after the drop
    r.w.set_state(PER_T, "1")
    r.w.set_state(PER_T, "0")
    await at(r, 1000)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_person_on_camera_at_due_holds_a_waived_close():
    """INV-MC (b): a person on the car camera now blocks the car close."""
    r = await make(opts=_opts(garage_manual_open_holdoff_min=0,
                              garage_empty_close_min=60))
    await drive_out(r)
    await at(r, 90)
    r.w.set_state(PER_T, "1")
    await at(r, 300)
    assert closes(r.w) == []
    r.w.set_state(PER_T, "0")
    await at(r, 330)
    assert closes(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_waived_deadline_outlives_the_manual_holdoff():
    """deadline = max(due + 300, hold-off end + 60): a presence input that
    clears at +610 (off at +490, 120 s clear) still gets the close."""
    r = await make(opts=_opts(garage_empty_close_min=60))
    r.w.set_state(PRES, "on")
    await drive_out(r)
    await at(r, 490)
    r.w.set_state(PRES, "off")
    await at(r, 609)
    assert closes(r.w) == []
    await at(r, 610)
    assert closes(r.w) == [DOOR]
    assert r.ctrl.last_decision["reason"] == "departure"


@pytest.mark.asyncio
async def test_car_binding_respects_occupancy():
    r = await make(opts=_opts(garage_empty_close_min=60))
    r.w.set_state(PRES, "on")
    await drive_out(r)
    await at(r, 2000)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_gone_needs_the_full_30s_hold():
    """A re-rise 29 s after the drop is the same car still moving."""
    r = await make(opts=_opts(garage_empty_close_min=60))
    await drive_out(r)
    await at(r, 69)
    r.w.set_state(CAR_A, "1")
    await at(r, 600)
    assert r.ctrl._depart_pending == {}
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_drop_timer_runs_the_departure():
    """Wire-in anchor: the 30 s drop timer, not the tick, binds."""
    r = await make()
    await drive_out(r)
    await r.w.advance(29)  # +69
    await settle()
    assert DOOR not in r.ctrl._depart_pending
    await r.w.advance(1)  # +70
    await settle()
    pend = r.ctrl._depart_pending[DOOR]
    assert pend["sources"] == {"car"}
    assert pend["due"] == T0 + timedelta(seconds=100)
    assert pend["car_waive"] is True
    await r.w.advance(30)  # +100: the car:<door> timer, no tick
    await settle()
    assert closes(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_home_edge_near_the_episode_is_arrival_evidence():
    r = await make(opts=_opts(security_auto_open_persons=[P]), person="not_home")
    r.w.set_state(SRC, "home")
    r.w.set_state(P, "home")  # home edge at T0
    await drive_out(r)
    await at(r, 300)
    assert r.ctrl._depart_pending == {}
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_dropout_mid_episode_clears_seen():
    r = await make(opts=_opts(garage_empty_close_min=60))
    r.w.set_state(CAR_T, "2")
    open_door(r)
    await at(r, 20)
    r.w.set_state(CAR_T, "1")          # a car leaves (fall) ...
    await at(r, 30)                    # ... seen at +25
    r.w.set_state(CAR_T, "unavailable")  # Frigate restart before gone
    r.w.set_state(CAR_T, "1")            # re-seeds, never an edge
    await at(r, 40)
    r.w.set_state(CAR_A, "1")            # later moving-count churn
    r.w.set_state(CAR_A, "0")
    await at(r, 600)
    assert r.ctrl._depart_pending == {}
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_count_change_with_door_closed_never_opens_or_binds():
    r = await make()
    r.w.set_state(CAR_A, "1")
    r.w.set_state(CAR_T, "2")
    r.w.set_state(CAR_A, "0")
    await at(r, 600)
    assert opens(r.w) == [] and closes(r.w) == []
    assert r.ctrl._car_ep == {}


@pytest.mark.asyncio
async def test_boot_with_door_open_starts_no_episode():
    r = await make(door="open")
    assert r.ctrl._car_ep == {}


@pytest.mark.asyncio
async def test_door_closed_cancels_the_car_binding():
    r = await make(opts=_opts(garage_empty_close_min=60))
    await drive_out(r)
    await at(r, 75)
    assert DOOR in r.ctrl._depart_pending
    r.w.set_state(DOOR, "closed")
    assert r.ctrl._depart_pending == {}
    assert [t for t in r.w.live_timers()] == []


@pytest.mark.asyncio
async def test_teardown_cancels_episode_and_car_timer():
    r = await make()
    await drive_out(r)
    await at(r, 75)  # binding armed (car:<door> timer)
    await r.ctrl.async_teardown()
    await r.w.advance(300)
    await settle()
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_teardown_mid_episode_drops_the_count_listener():
    r = await make()
    r.w.set_state(CAR_T, "2")
    open_door(r)
    await at(r, 20)
    r.w.set_state(CAR_A, "1")  # seen; episode live
    await r.ctrl.async_teardown()
    assert r.ctrl._car_ep == {}
    assert not [x for x in r.w.listeners if x["active"] and CAR_A in x["ids"]]


@pytest.mark.asyncio
async def test_kill_switch_off_no_car_binding(monkeypatch):
    monkeypatch.setattr(GA, "GARAGE_CAR_DEPART_ENABLED", False)
    r = await make(opts=_opts(garage_empty_close_min=60))
    await drive_out(r)
    await at(r, 600)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_phone_and_car_bindings_merge_into_one_entry():
    r = await make()
    await drive_out(r)
    r.w.set_state(SRC, "not_home")
    r.w.set_state(P, "not_home")  # phone edge at +40
    await r.w.advance(30)  # +70: hold confirmed (10 s) and car gone
    await settle()
    pend = r.ctrl._depart_pending[DOOR]
    assert pend["sources"] == {"phone", "car"}
    assert pend["due"] == T0 + timedelta(seconds=100)
    await at(r, 100)
    assert closes(r.w) == [DOOR]
    assert r.ctrl.last_decision["sources"] == ["car", "phone"]


# ------------------------------------------------- D1: moving-car blocker


@pytest.mark.asyncio
async def test_moving_car_blocks_close_and_is_capped_at_120s():
    r = await make(opts=_opts(garage_manual_open_holdoff_min=0))
    open_door(r)
    await at(r, 250)
    r.w.set_state(CAR_A, "1")  # a stuck / slow track from +250
    await at(r, 369)
    assert closes(r.w) == []
    assert any(b.startswith("car_moving:") for b in r.ctrl.close_blockers(DOOR))
    await at(r, 370)
    assert closes(r.w) == [DOOR]


# ----------------------------------------------------- arrival confirmation


@pytest.mark.asyncio
async def test_seen_after_ura_open_labels_the_arrival():
    r = await make()
    seen = []
    r.ao.note_car_entry = lambda door, at_: seen.append((door, at_))
    r.ctrl._last_cmd[DOOR] = ("open_cover", T0)  # URA opened it just now
    open_door(r)
    await at(r, 20)
    r.w.set_state(CAR_T, "2")  # a car comes in
    await at(r, 24)
    assert seen == []
    await at(r, 25)
    assert seen == [(DOOR, T0 + timedelta(seconds=20))]
    assert opens(r.w) == []


@pytest.mark.asyncio
async def test_note_car_entry_marks_arrival_and_calibrator_entry():
    r = await make()
    notes, arrivals = [], []
    r.ao._calibrator = lambda: SimpleNamespace(
        note_outcome=lambda *a: notes.append(a))
    r.ao._note_arrival = lambda door, at_: arrivals.append((door, at_))
    r.ao.last_open = {"door": DOOR, "person": P}
    r.ao.note_car_entry(DOOR, T0)
    assert arrivals == [(DOOR, T0)]
    assert notes == [(GA._DECISION_ID, P, DOOR, "entry", T0)]


# ----------------------------------------------------------- trip-wire


@pytest.mark.asyncio
async def test_silent_car_signal_pages_once_after_five_unseen_opens():
    r = await make(opts=_opts(garage_empty_close_min=60))
    t = 0
    for _ in range(5):
        open_door(r)
        t += 60
        await at(r, t)
        r.w.set_state(DOOR, "closed")
    await at(r, t + 30)
    pages = [p for p in r.nm.pages if p["hazard_type"] == "garage_car_signal_silent"]
    assert len(pages) == 1
    await at(r, t + 60)
    assert len([p for p in r.nm.pages
                if p["hazard_type"] == "garage_car_signal_silent"]) == 1


@pytest.mark.asyncio
async def test_four_unseen_opens_do_not_page():
    r = await make(opts=_opts(garage_empty_close_min=60))
    t = 0
    for _ in range(4):
        open_door(r)
        t += 60
        await at(r, t)
        r.w.set_state(DOOR, "closed")
    await at(r, t + 30)
    assert not [p for p in r.nm.pages if p["hazard_type"] == "garage_car_signal_silent"]


@pytest.mark.asyncio
async def test_car_after_a_ura_open_is_an_arrival_not_a_departure():
    r = await make(opts=_opts(garage_empty_close_min=60))
    r.ao.note_car_entry = lambda door, at_: None
    r.ctrl._last_cmd[DOOR] = ("open_cover", T0)
    r.w.set_state(CAR_T, "2")
    open_door(r)
    await at(r, 20)
    r.w.set_state(CAR_A, "1")
    await at(r, 40)
    r.w.set_state(CAR_T, "1")
    r.w.set_state(CAR_A, "0")
    await at(r, 300)
    assert r.ctrl._depart_pending == {}
    assert closes(r.w) == []



# ------------------------------------------- two-NVR cross-check (operator)


@pytest.mark.asyncio
async def test_two_nvr_agreement_allows_the_close():
    r = await make(cross="off")
    r.w.set_state(CAR_T, "2")
    open_door(r)
    await at(r, 20)
    r.w.set_state(CAR_A, "1")
    await at(r, 30)
    r.w.set_state(PROT_VEH, "on")   # Protect saw the vehicle mid-episode
    r.w.set_state(PROT_VEH, "off")
    await at(r, 40)
    r.w.set_state(CAR_T, "1")
    r.w.set_state(CAR_A, "0")
    await at(r, 100)
    assert closes(r.w) == [DOOR]
    snap = r.ctrl.snapshot()["garage_auto_car_last_gone"][DOOR]
    assert snap["path"] == "cross_agree"


@pytest.mark.asyncio
async def test_two_nvr_frigate_only_car_blocks_the_close():
    """Only the SAME family's vehicle leg fired: never corroboration."""
    r = await make(cross="off", opts=_opts(garage_empty_close_min=60))
    r.w.seed(FRIG_VEH, "off", {}, LONG_AGO)
    r.w.set_state(CAR_T, "2")
    open_door(r)
    await at(r, 20)
    r.w.set_state(CAR_A, "1")
    await at(r, 38)
    r.w.set_state(FRIG_VEH, "on")
    await at(r, 40)
    r.w.set_state(CAR_T, "1")
    r.w.set_state(CAR_A, "0")
    r.w.set_state(FRIG_VEH, "off")
    await at(r, 1000)
    assert closes(r.w) == []
    assert r.ctrl.snapshot()["garage_auto_car_last_gone"][DOOR]["path"] == "cross_disagree"


@pytest.mark.asyncio
async def test_two_nvr_hit_outside_the_slack_window_blocks():
    """Protect on 16 s before the seen (slack 15) is not this car."""
    r = await make(cross="off", opts=_opts(garage_empty_close_min=60))
    r.w.set_state(CAR_T, "2")
    open_door(r)
    await at(r, 4)
    r.w.set_state(PROT_VEH, "on")
    r.w.set_state(PROT_VEH, "off")
    await at(r, 20)
    r.w.set_state(CAR_A, "1")
    await at(r, 40)
    r.w.set_state(CAR_T, "1")
    r.w.set_state(CAR_A, "0")
    await at(r, 1000)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_two_nvr_hit_inside_the_slack_after_gone_agrees():
    r = await make(cross="off")
    await drive_out(r)  # drop at +40
    await at(r, 55)     # gone + 15
    r.w.set_state(PROT_VEH, "on")
    r.w.set_state(PROT_VEH, "off")
    await at(r, 100)
    assert closes(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_other_family_unavailable_falls_back_to_settle():
    r = await make(cross="unavailable")
    await drive_out(r)
    await at(r, 100)
    assert closes(r.w) == [DOOR]
    assert r.ctrl.snapshot()["garage_auto_car_last_gone"][DOOR]["path"] == "single_twin_down"


@pytest.mark.asyncio
async def test_single_nvr_house_uses_settle():
    r = await make()
    await drive_out(r)
    await at(r, 100)
    assert r.ctrl.snapshot()["garage_auto_car_last_gone"][DOOR]["path"] == "settle"



@pytest.mark.asyncio
async def test_twin_lost_on_owner_falls_back_to_single_source():
    """Rule 2: owner says the Protect twin is LOST (legs still read off)."""
    tw = _Twins()
    r = await make(cross="off", twins=tw)
    tw.lost["dev_prot_in"] = T0
    await drive_out(r)
    await at(r, 100)
    assert closes(r.w) == [DOOR]
    assert r.ctrl.snapshot()["garage_auto_car_last_gone"][DOOR]["path"] == "single_twin_down"


@pytest.mark.asyncio
async def test_frigate_down_car_path_does_nothing():
    """Rule 3: the car camera's own device LOST: no episode, no binding,
    no arrival label; the phone path is untouched."""
    tw = _Twins()
    r = await make(cross="off", twins=tw)
    tw.lost["dev_in"] = T0
    await drive_out(r)
    assert r.ctrl._car_ep == {}
    await at(r, 300)
    assert DOOR not in r.ctrl._depart_pending


@pytest.mark.asyncio
async def test_twin_down_mid_episode_uses_path_at_gone():
    """Rule 4: twin live at the seen, LOST by the gone -> single source."""
    tw = _Twins()
    r = await make(cross="off", twins=tw)
    r.w.set_state(CAR_T, "2")
    open_door(r)
    await at(r, 20)
    r.w.set_state(CAR_A, "1")
    tw.lost["dev_prot_in"] = T0 + timedelta(seconds=50)  # after the seen (+40)
    await at(r, 40)
    r.w.set_state(CAR_T, "1")
    r.w.set_state(CAR_A, "0")
    await at(r, 100)
    assert closes(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_twin_vehicle_detection_switched_off_is_single_source():
    """Rule 5: Protect vehicle detection off on the twin device."""
    r = await make(cross="off")
    r.w.set_state(PROT_SW, "off")
    await drive_out(r)
    await at(r, 100)
    assert closes(r.w) == [DOOR]
    assert r.ctrl.snapshot()["garage_auto_car_last_gone"][DOOR]["path"] == "single_twin_off"


async def _disagree_episodes(r, n, start=0):
    t = start
    for _ in range(n):
        r.w.set_state(CAR_T, "2")
        r.w.set_state(DOOR, "opening")
        r.w.set_state(DOOR, "open")
        await at(r, t + 20)
        r.w.set_state(CAR_A, "1")
        await at(r, t + 40)
        r.w.set_state(CAR_T, "1")
        r.w.set_state(CAR_A, "0")
        await at(r, t + 80)
        r.w.set_state(DOOR, "closed")
        t += 100
    return t


def _xpages(r):
    return [p for p in r.nm.pages if p["hazard_type"] == "garage_car_xcheck_disagree"]


@pytest.mark.asyncio
async def test_chronic_disagreement_pages_once_at_three():
    r = await make(cross="off", opts=_opts(garage_empty_close_min=60))
    t = await _disagree_episodes(r, 2)
    assert _xpages(r) == []
    t = await _disagree_episodes(r, 1, t)
    assert len(_xpages(r)) == 1
    assert _xpages(r)[0]["severity"].name == "MEDIUM"
    await _disagree_episodes(r, 2, t)
    assert len(_xpages(r)) == 1
    snap = r.ctrl.snapshot()["garage_auto_car_xcheck"]
    assert snap["disagree_total"][DOOR] == 5
    assert snap["streak"][DOOR] == {"streak": 5, "paged": True}


@pytest.mark.asyncio
async def test_chronic_disagreement_throttle_survives_restart():
    r = await make(cross="off", opts=_opts(garage_empty_close_min=60))
    r.ctrl._schedule_store_ok = True
    saved = {}
    r.ctrl._get_schedule_store = lambda: SimpleNamespace(
        async_delay_save=lambda fn, d: saved.update(fn()))
    await _disagree_episodes(r, 3)
    assert len(_xpages(r)) == 1
    assert saved["car_xcheck"][DOOR] == {"streak": 3, "paged": True}

    async def _load():
        return dict(saved)

    r2 = await make(cross="off", opts=_opts(garage_empty_close_min=60))
    r2.ctrl._get_schedule_store = lambda: SimpleNamespace(
        async_load=_load, async_delay_save=lambda fn, d: None)
    await r2.ctrl._async_setup_schedule(r2.w.now)
    await _disagree_episodes(r2, 3)
    assert _xpages(r2) == []


def test_twin_health_device_lost_public_read():
    CTH = load("domain_coordinators.camera_twin_health")
    th = CTH.CameraTwinHealth.__new__(CTH.CameraTwinHealth)
    th._notlive_since = {"d1": T0 - timedelta(seconds=121), "d2": T0 - timedelta(seconds=119)}
    th._seen_real = {"d1", "d2"}
    th._setup_at = T0 - timedelta(hours=1)
    assert th.device_lost("d1", T0) is True
    assert th.device_lost("d2", T0) is False
    assert th.device_lost("d3", T0) is False
    assert th.device_lost(None, T0) is False



# --------------------------------------------------------- review fix-up


@pytest.mark.asyncio
async def test_total_blip_under_the_seen_hold_is_no_episode():
    """B-1/D-M1 repro: manual open, a parked car's total drops 1->0->1 for
    4 s (IR flip / shadow) -> no seen, no binding."""
    r = await make(car_total="1", opts=_opts(garage_empty_close_min=60))
    open_door(r)
    await at(r, 120)
    r.w.set_state(CAR_T, "0")
    await at(r, 124)
    r.w.set_state(CAR_T, "1")
    await at(r, 1000)
    assert r.ctrl._depart_pending == {}
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_rise_and_return_is_not_a_departure():
    """Only a sustained FALL binds a car close."""
    r = await make(car_total="1", opts=_opts(garage_empty_close_min=60))
    open_door(r)
    await at(r, 20)
    r.w.set_state(CAR_T, "2")
    await at(r, 30)
    r.w.set_state(CAR_T, "1")
    await at(r, 300)
    assert r.ctrl._depart_pending == {}
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_moving_count_alone_never_starts_an_episode():
    r = await make(opts=_opts(garage_empty_close_min=60))
    open_door(r)
    await at(r, 20)
    r.w.set_state(CAR_A, "1")
    await at(r, 60)
    r.w.set_state(CAR_A, "0")
    await at(r, 1000)
    assert DOOR not in r.ctrl.snapshot()["garage_auto_car_last_gone"]
    assert r.ctrl._depart_pending == {}


@pytest.mark.asyncio
async def test_no_twin_and_no_healthy_input_means_no_waiver():
    r = await make(opts=_opts(garage_empty_close_min=60))
    r.w.set_state(MOT, "unavailable")
    r.w.set_state(PRES, "unavailable")
    await drive_out(r)
    await at(r, 75)
    assert r.ctrl._depart_pending[DOOR]["car_waive"] is False


@pytest.mark.asyncio
async def test_no_twin_one_clear_input_keeps_the_waiver():
    r = await make(opts=_opts(garage_empty_close_min=60))
    r.w.set_state(PRES, "unavailable")
    await drive_out(r)
    await at(r, 75)
    assert r.ctrl._depart_pending[DOOR]["car_waive"] is True


@pytest.mark.asyncio
async def test_merged_phone_and_car_checks_the_car_camera():
    """A-1/D-M2: person on the car camera at the car's (earlier) due."""
    r = await make()
    await drive_out(r)
    await at(r, 70)
    r.w.set_state(SRC, "not_home")
    r.w.set_state(P, "not_home")  # phone edge +70: phone due +130
    await r.w.advance(10)
    await settle()
    assert r.ctrl._depart_pending[DOOR]["sources"] == {"phone", "car"}
    r.w.set_state(PER_T, "1")  # someone walks in before the car due (+100)
    await at(r, 200)
    assert closes(r.w) == []
    r.w.set_state(PER_T, "0")
    await at(r, 230)
    assert closes(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_camera_without_person_count_gives_no_car_path():
    r = await make()
    ents = r.ctrl._er_fn().entities
    ents.pop(PER_T)
    r.ctrl._inputs_cache.clear()
    src = r.ctrl.door_inputs(DOOR).car
    assert src.cameras == [] and src.source == "none"
    assert any("person count" in h for h in src.health)


@pytest.mark.asyncio
async def test_unreadable_moving_count_holds_only_the_car_close():
    r = await make(opts=_opts(garage_empty_close_min=60))
    await drive_out(r)
    await at(r, 75)
    r.w.set_state(CAR_A, "unavailable")
    await at(r, 300)
    assert closes(r.w) == []
    r.w.set_state(CAR_A, "0")
    await at(r, 330)
    assert closes(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_frigate_outage_does_not_hold_the_empty_garage_close():
    """Pre-existing D1 close fires as before with the car counts unreadable."""
    r = await make(opts=_opts(garage_manual_open_holdoff_min=0))
    open_door(r)
    r.w.set_state(CAR_A, "unavailable")
    r.w.set_state(CAR_T, "unavailable")
    await at(r, 299)
    assert closes(r.w) == []
    await at(r, 300)
    assert closes(r.w) == [DOOR]
    assert r.ctrl.last_decision["reason"] == "empty_garage"


@pytest.mark.asyncio
async def test_open_log_survives_restart_for_the_silent_wire():
    r = await make(opts=_opts(garage_empty_close_min=60))
    r.ctrl._schedule_store_ok = True
    saved = {}
    r.ctrl._get_schedule_store = lambda: SimpleNamespace(
        async_delay_save=lambda fn, d: saved.update(fn()))
    t = 0
    for _ in range(3):
        open_door(r)
        t += 60
        await at(r, t)
        r.w.set_state(DOOR, "closed")
    assert len(saved["car_open_log"]) == 3

    async def _load():
        return dict(saved)

    r2 = await make(opts=_opts(garage_empty_close_min=60))
    r2.ctrl._get_schedule_store = lambda: SimpleNamespace(
        async_load=_load, async_delay_save=lambda fn, d: None)
    await r2.ctrl._async_setup_schedule(r2.w.now)
    t2 = t
    for _ in range(2):
        open_door(r2)
        t2 += 60
        await at(r2, t2)
        r2.w.set_state(DOOR, "closed")
    await at(r2, t2 + 30)
    assert len([p for p in r2.nm.pages
                if p["hazard_type"] == "garage_car_signal_silent"]) == 1


def test_device_lost_is_false_with_the_twin_rule_off(monkeypatch):
    CTH = load("domain_coordinators.camera_twin_health")
    th = CTH.CameraTwinHealth.__new__(CTH.CameraTwinHealth)
    th._notlive_since = {"d1": T0 - timedelta(seconds=500)}
    th._seen_real = {"d1"}
    th._setup_at = T0 - timedelta(hours=1)
    monkeypatch.setattr(CTH, "_twin_rule", lambda: False)
    assert th.device_lost("d1", T0) is False


@pytest.mark.asyncio
async def test_car_start_failure_still_stamps_the_manual_holdoff():
    r = await make()

    def _boom(*a, **k):
        raise RuntimeError("x")

    r.ctrl._car_start = _boom
    open_door(r)
    assert r.ctrl._holdoff_kind.get(DOOR) == "manual"
    assert r.ctrl._holdoff_until[DOOR] == T0 + timedelta(seconds=600)


@pytest.mark.asyncio
async def test_car_arriving_after_gone_cancels_the_car_close():
    r = await make(opts=_opts(garage_empty_close_min=60))
    await drive_out(r)  # gone confirmed at +70, due +100
    await at(r, 75)
    assert DOOR in r.ctrl._depart_pending
    r.w.set_state(CAR_T, "2")  # another car pulls in
    await at(r, 81)
    assert r.ctrl._depart_pending == {}
    await at(r, 400)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_fall_after_a_ura_open_is_not_an_entry_label():
    """D LOW decision: only a sustained RISE labels an arrival, so a car
    leaving (or a lost parked car) cannot suppress the no-entry close."""
    r = await make()
    seen = []
    r.ao.note_car_entry = lambda door, at_: seen.append(door)
    r.ctrl._last_cmd[DOOR] = ("open_cover", T0)
    r.w.set_state(CAR_T, "2")
    open_door(r)
    await at(r, 20)
    r.w.set_state(CAR_T, "1")
    await at(r, 60)
    assert seen == []
