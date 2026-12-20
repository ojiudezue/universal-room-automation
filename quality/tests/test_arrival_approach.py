"""GARAGE-ARRIVE-DEPART-AUTO-1 D3: the arrival-confidence producer
(arrival_approach.py, PLANNING_garage_arrive_depart.md rev 2 §5 D3).

Pure state functions with literal boundaries, then the REAL
ArrivalApproachProducer on the lockout World harness with a fake entity
REGISTRY (platform / device_id): GPS vs BLE vs skipped iCloud3 trackers and
the in-car entity are resolved only through it. Asserts the F5 fact the
producer publishes (score, ring id, groups), the calibrator evaluations, the
consumer notification, and that it calls no service.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from _lockout_harness import TZ, FakeEntry, World, assert_loop_callback, load

const = load("const")
AA = load("arrival_approach")
DC = load("domain_coordinators.decision_calibration")

T0 = datetime(2026, 12, 20, 17, 0, 0, tzinfo=TZ)
HOME = (30.0, -97.0)
P = "person.oji"
GPS = "device_tracker.oji_iphone"
GPS2 = "device_tracker.oji_ipad"
IC3 = "device_tracker.oji_icloud3"
BLE = "device_tracker.oji_iphone_bermuda"
CAR = "binary_sensor.oji_iphone_carplay"
CAR_OTHER = "binary_sensor.ada_phone_carplay"
DOOR = "cover.garage_b"
VEH = "binary_sensor.garage_b_vehicle"
M_PER_DEG_LAT = 111194.93  # 6371 km * pi / 180


def lat_at(m):
    return HOME[0] + m / M_PER_DEG_LAT


# ----------------------------------------------------------------- pure


def test_phone_gps_state_boundaries():
    f = AA.phone_gps_state
    assert f(500.0, None, False, radius_m=1500) == "near"
    assert f(500.1, None, False, radius_m=1500) == "ring"
    assert f(1500.0, 19.9, False, radius_m=1500) == "ring"
    assert f(1500.0, 20.0, False, radius_m=1500) == "approach"
    assert f(1500.1, 80.0, False, radius_m=1500) == "far"
    assert f(None, None, False, radius_m=1500) == "unknown"
    assert f(9000.0, None, True, radius_m=1500) == "home"


def test_in_car_and_ble_and_vehicle_states():
    assert AA.in_car_state(["off", "CarPlay"]) == "on"
    assert AA.in_car_state(["Automotive"]) == "on"
    assert AA.in_car_state(["in_vehicle"]) == "on"
    assert AA.in_car_state(["off", "unavailable"]) == "off"
    assert AA.in_car_state(["unavailable", None]) == "unknown"
    assert AA.ble_state(["not_home", "home"]) == "home"
    assert AA.ble_state(["unknown"]) == "unknown"
    now = T0
    assert AA.vehicle_state([("off", now - timedelta(seconds=29))], now) == "on"
    assert AA.vehicle_state([("off", now - timedelta(seconds=30))], now) == "off"
    assert AA.vehicle_state([], now) == "unknown"


def test_gate_minimum_signal_rule():
    assert AA.gate({"in_car": "on"}, ("in_car",))
    assert not AA.gate({"in_car": "off"}, ("in_car",))
    assert not AA.gate({}, ("in_car",))
    assert AA.gate({}, ())  # empty = score only
    assert not AA.gate({"in_car": "on"}, ("nonsense",))  # fail closed
    assert AA.gate({"in_car": "on", "house_ble": "home"}, ("in_car", "house_ble"))
    assert not AA.gate({"in_car": "on", "house_ble": "away"}, ("in_car", "house_ble"))


def test_haversine_one_degree_latitude():
    assert AA.haversine_m(0, 0, 1, 0) == pytest.approx(M_PER_DEG_LAT, rel=1e-6)


# ------------------------------------------------------------- producer


class _Reg:
    def __init__(self, e):
        self.e = e

    def async_get(self, k):
        return self.e.get(k)


class _Cal:
    def __init__(self):
        self.evals = []
        self.ended = []

    def result(self, did):
        return DC.CalibrationResult(
            state="training", table_version=7,
            lr_table={"base_odds": 0.25,
                      "signals": {"phone_gps": {"near": 8.0, "approach": 3.0, "ring": 1.5},
                                  "in_car": {"on": 4.0, "off": 0.5}}})

    def evaluate(self, did, subj, target, now, signals, *, table_version, episode_hint=None,
                 acted=False):
        self.evals.append((subj, target, dict(signals), table_version, episode_hint))

    def end_episode(self, did, subj, target, now):
        self.ended.append((subj, target, now))


def _opts(**over):
    o = {"security_auto_open_persons": [P], "security_garage_entities": [DOOR],
         "person_in_car_entities": [CAR, CAR_OTHER]}
    o.update(over)
    return o


async def rig(opts=None, trackers=(GPS, IC3, BLE)):
    w = World(T0, opts if opts is not None else _opts(),
              entry_type=const.ENTRY_TYPE_COORDINATOR_MANAGER)
    w.hass.config = SimpleNamespace(latitude=HOME[0], longitude=HOME[1])
    cal = _Cal()
    heard = []
    w.hass.data[const.DOMAIN] = {"decision_calibrator": cal,
                                 "arrival_confidence_listeners": [
                                     lambda p, d: heard.append((p, d))]}
    reg = _Reg({
        GPS: SimpleNamespace(platform="mobile_app", device_id="dev_phone"),
        GPS2: SimpleNamespace(platform="mobile_app", device_id="dev_ipad"),
        IC3: SimpleNamespace(platform="icloud3", device_id="dev_ic3"),
        BLE: SimpleNamespace(platform="bermuda", device_id="dev_bermuda"),
        CAR: SimpleNamespace(platform="mobile_app", device_id="dev_phone"),
        CAR_OTHER: SimpleNamespace(platform="mobile_app", device_id="dev_other"),
    })
    away_since = T0 - timedelta(hours=3)
    w.seed(P, "not_home", {"device_trackers": list(trackers), "source": GPS}, away_since)
    w.seed(GPS, "not_home", {"source_type": "gps", "latitude": lat_at(5000),
                             "longitude": HOME[1]}, away_since)
    w.seed(GPS2, "not_home", {"source_type": "gps", "latitude": lat_at(9000),
                              "longitude": HOME[1]}, away_since)
    w.seed(IC3, "not_home", {"source_type": "gps", "latitude": lat_at(100),
                             "longitude": HOME[1]}, away_since)
    w.seed(BLE, "not_home", {}, away_since)
    w.seed(CAR, "off", {}, away_since)
    w.seed(CAR_OTHER, "on", {}, away_since)
    w.seed(VEH, "off", {}, away_since)
    intervals = []
    prod = AA.ArrivalApproachProducer(
        w.hass, now=w.clock, track_state=w.track_state,
        track_interval=lambda h, cb, d: (intervals.append((cb, d)), lambda: None)[1],
        entity_registry=lambda: reg, vehicle_legs=lambda door: [VEH],
    )
    await prod.async_setup()
    return SimpleNamespace(w=w, prod=prod, cal=cal, heard=heard, intervals=intervals)


def gps(r, m, eid=GPS):
    r.w.set_state(eid, "not_home", {"source_type": "gps", "latitude": lat_at(m),
                                    "longitude": HOME[1]})


@pytest.mark.asyncio
async def test_registry_resolution_skips_icloud3_and_maps_in_car_by_device():
    r = await rig()
    res = r.prod.resolve(P)
    assert res == {"gps": [GPS], "ble": [BLE], "in_car": [CAR]}


@pytest.mark.asyncio
async def test_in_car_dict_mapping_is_explicit():
    r = await rig(_opts(person_in_car_entities={P: [CAR_OTHER]}))
    assert r.prod.resolve(P)["in_car"] == [CAR_OTHER]


@pytest.mark.asyncio
async def test_far_away_opens_no_ring_and_evaluates_nothing():
    r = await rig()
    gps(r, 3000)
    assert r.cal.evals == [] and r.prod.get_arrival_confidence(P, DOOR) is None


@pytest.mark.asyncio
async def test_inside_radius_opens_ring_scores_and_notifies():
    r = await rig()
    gps(r, 1400)
    rec = r.prod.get_arrival_confidence(P, DOOR)
    assert rec is not None
    score, hint, fired, tv = rec
    # ring state, in_car off: odds 0.25 * 1.5 * 0.5 = 0.1875 -> 0.1578...
    assert score == pytest.approx(0.1875 / 1.1875)
    assert tv == 7 and hint
    assert r.cal.evals[-1][:2] == (P, DOOR)
    assert r.cal.evals[-1][2]["phone_gps"] == "ring"
    assert r.heard[-1] == (P, DOOR)
    assert r.w.calls == []  # acts on nothing


@pytest.mark.asyncio
async def test_in_car_raises_the_score_and_counts_once():
    r = await rig()
    gps(r, 400)
    r.w.set_state(CAR, "on")
    score = r.prod.get_arrival_confidence(P, DOOR)[0]
    assert score == pytest.approx(8.0 / 9.0)  # 0.25 * 8 * 4 = 8
    assert sorted(r.prod.get_arrival_confidence(P, DOOR)[2]) == ["in_car", "phone_gps"]


@pytest.mark.asyncio
async def test_two_gps_devices_are_one_contribution():
    """INV-G5: a second GPS tracker (the iPad) never adds a second LR."""
    r = await rig(trackers=(GPS, GPS2, BLE))
    gps(r, 400)
    gps(r, 300, eid=GPS2)
    score = r.prod.get_arrival_confidence(P, DOOR)[0]
    # ONE phone_gps LR (near = 8) x in_car off (0.5) x base 0.25 = odds 1.0.
    # Two near trackers counted twice would give odds 8.0 (0.889).
    assert score == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_closing_speed_from_successive_fixes():
    r = await rig()
    gps(r, 1450)
    await r.w.advance(10)
    gps(r, 1300)  # 150 m in 10 s = 54 km/h, inside radius
    assert r.prod.latest(P, DOOR)["signals"]["phone_gps"] == "approach"


@pytest.mark.asyncio
async def test_not_away_long_enough_opens_no_ring():
    r = await rig()
    r.w.seed(P, "not_home", {"device_trackers": [GPS, IC3, BLE], "source": GPS},
             T0 - timedelta(minutes=14, seconds=59))
    gps(r, 400)
    assert r.prod.get_arrival_confidence(P, DOOR) is None


@pytest.mark.asyncio
async def test_ring_ends_120s_after_home_and_ends_the_episode():
    r = await rig()
    gps(r, 400)
    r.w.set_state(P, "home")
    await r.w.advance(120)
    r.prod.update(P)
    assert r.prod.get_arrival_confidence(P, DOOR) is not None
    await r.w.advance(1)
    r.prod.update(P)
    assert r.prod.get_arrival_confidence(P, DOOR) is None
    assert r.cal.ended and r.cal.ended[-1][:2] == (P, DOOR)


@pytest.mark.asyncio
async def test_turn_away_ends_the_ring():
    r = await rig()
    gps(r, 1000)
    gps(r, 1600)
    assert r.prod.get_arrival_confidence(P, DOOR) is None
    assert r.cal.ended


@pytest.mark.asyncio
async def test_ring_max_900s():
    r = await rig()
    gps(r, 1000)
    await r.w.advance(901)
    gps(r, 1000)
    assert r.prod.get_arrival_confidence(P, DOOR) is None


@pytest.mark.asyncio
async def test_not_allowlisted_person_is_ignored():
    r = await rig(_opts(security_auto_open_persons=[]))
    gps(r, 400)
    assert r.cal.evals == []


@pytest.mark.asyncio
async def test_vehicle_leg_is_a_signal():
    r = await rig()
    gps(r, 400)
    r.w.set_state(VEH, "on")
    assert r.prod.latest(P, DOOR)["signals"]["camera_vehicle"] == "on"


@pytest.mark.asyncio
async def test_callbacks_are_loop_callbacks_and_teardown_unsubscribes():
    r = await rig()
    for rec in r.w.listeners:
        assert_loop_callback(rec["cb"])
    assert_loop_callback(r.intervals[0][0])
    await r.prod.async_teardown()
    assert not any(rec["active"] for rec in r.w.listeners)
    gps(r, 400)
    assert r.cal.evals == []


@pytest.mark.asyncio
async def test_person_coordinator_publishes_and_reads_the_producer(monkeypatch):
    PC = load("person_coordinator")
    r = await rig()

    class _Fake:
        def __init__(self, hass):
            self.hass = hass

        async def async_setup(self):
            pass

        def get_arrival_confidence(self, p, d):
            return (0.9, "ep", ["in_car"], 3)

    monkeypatch.setattr(AA, "ArrivalApproachProducer", _Fake)
    pc = PC.PersonTrackingCoordinator.__new__(PC.PersonTrackingCoordinator)
    pc.hass = r.w.hass
    pc.arrival_approach = None
    await pc.async_setup_arrival_approach()
    assert r.w.hass.data[const.DOMAIN]["arrival_approach"] is pc.arrival_approach
    assert pc.get_arrival_confidence(P, DOOR) == (0.9, "ep", ["in_car"], 3)


@pytest.mark.asyncio
async def test_person_coordinator_teardown_stops_the_producer():
    PC = load("person_coordinator")
    r = await rig()
    pc = PC.PersonTrackingCoordinator.__new__(PC.PersonTrackingCoordinator)
    pc.hass = r.w.hass
    pc._proxy_unsub = None
    pc._fleet_save_pending = False
    pc._fleet_store = None
    pc.arrival_approach = r.prod
    r.w.hass.data[const.DOMAIN]["arrival_approach"] = r.prod
    await pc.async_teardown()
    assert "arrival_approach" not in r.w.hass.data[const.DOMAIN]
    assert not any(rec["active"] for rec in r.w.listeners)


@pytest.mark.asyncio
async def test_stale_closing_speed_expires_after_300_s():
    """A-M2: no new fix for > 300 s drops the closing speed (ring, not
    approach); at exactly 300 s it still holds."""
    r = await rig()
    gps(r, 1450)
    await r.w.advance(10)
    gps(r, 1300)
    assert r.prod.latest(P, DOOR)["signals"]["phone_gps"] == "approach"
    await r.w.advance(300)
    assert r.prod.signals(P, DOOR, r.w.now)["phone_gps"] == "approach"
    await r.w.advance(1)
    assert r.prod.signals(P, DOOR, r.w.now)["phone_gps"] == "ring"
