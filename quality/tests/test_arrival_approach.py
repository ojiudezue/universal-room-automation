"""GARAGE-ARRIVE-DEPART-AUTO-1 D3: the arrival-confidence producer
(arrival_approach.py, PLANNING_garage_arrive_depart.md rev 2 §5 D3).

Pure state functions with literal boundaries, then the REAL
ArrivalApproachProducer on the lockout World harness with a fake entity
REGISTRY (platform / device_id): GPS vs BLE trackers, the profile-linked
iCloud3 tracker (garage completion B2a: linked inside URA, never added to the
HA person; an iCloud3 tracker mirroring an app tracker is one source) and the
in-car entity are resolved only through it. Asserts the F5 fact the producer
publishes (score, ring id, groups), the calibrator evaluations, the consumer
notification, and that it calls no service. Every resident is scored (T10 /
INV-C4); the allowlist gates ACTING in the Security coordinator.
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
        for k, v in e.items():
            if not hasattr(v, "entity_id"):
                v.entity_id = k

    @property
    def entities(self):
        return self.e

    def async_get(self, k):
        return self.e.get(k)


def _mobile_entry(entry_id, os_name, user_id=None, webhook_id=None):
    """A mobile_app config entry (GARAGE-ONE-STEP-TURN-ON-1: phones are
    recognised by the entry's `os_name`, a registry fact, never a name)."""
    e = FakeEntry({"os_name": os_name, "user_id": user_id,
                   "webhook_id": webhook_id or f"wh_{entry_id}"}, {}, entry_id=entry_id)
    e.domain = "mobile_app"
    return e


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


def _profile(**fields):
    """CM option ``person_profiles`` for P (keyed by person entity id)."""
    return {"person_profiles": {P: dict(fields)}}


async def rig(opts=None, trackers=(GPS, BLE), ic3_attrs=None):
    w = World(T0, opts if opts is not None else _opts(),
              entry_type=const.ENTRY_TYPE_COORDINATOR_MANAGER)
    w.hass.config = SimpleNamespace(latitude=HOME[0], longitude=HOME[1])
    cal = _Cal()
    heard = []
    w.hass.data[const.DOMAIN] = {"decision_calibrator": cal,
                                 "arrival_confidence_listeners": [
                                     lambda p, d: heard.append((p, d))]}
    reg = _Reg({
        GPS: SimpleNamespace(platform="mobile_app", device_id="dev_phone",
                             config_entry_id="ma_phone"),
        GPS2: SimpleNamespace(platform="mobile_app", device_id="dev_ipad",
                              config_entry_id="ma_ipad"),
        IC3: SimpleNamespace(platform="icloud3", device_id="dev_ic3"),
        BLE: SimpleNamespace(platform="bermuda", device_id="dev_bermuda"),
        CAR: SimpleNamespace(platform="mobile_app", device_id="dev_phone",
                             config_entry_id="ma_phone", unique_id="wh_ma_phone_carplay_x"),
        CAR_OTHER: SimpleNamespace(platform="mobile_app", device_id="dev_other"),
    })
    w.extra_entries.extend([_mobile_entry("ma_phone", "iOS"),
                            _mobile_entry("ma_ipad", "iPadOS")])
    away_since = T0 - timedelta(hours=3)
    w.seed(P, "not_home", {"device_trackers": list(trackers), "source": GPS}, away_since)
    w.seed(GPS, "not_home", {"source_type": "gps", "latitude": lat_at(5000),
                             "longitude": HOME[1]}, away_since)
    w.seed(GPS2, "not_home", {"source_type": "gps", "latitude": lat_at(9000),
                              "longitude": HOME[1]}, away_since)
    w.seed(IC3, "not_home", {"source_type": "gps", "latitude": lat_at(100),
                             "longitude": HOME[1], **(ic3_attrs or {})}, away_since)
    w.seed(BLE, "not_home", {}, away_since)
    w.seed(CAR, "off", {}, away_since)
    w.seed(CAR_OTHER, "on", {}, away_since)
    w.seed(VEH, "off", {}, away_since)
    intervals = []
    prod = AA.ArrivalApproachProducer(
        w.hass, now=w.clock, track_state=w.track_state,
        track_interval=lambda h, cb, d: (intervals.append((cb, d)), lambda: None)[1],
        entity_registry=lambda: reg, vehicle_legs=lambda door: [VEH],
        boot_at=T0 - timedelta(days=30),  # seeded fixes are real, not restored
    )
    await prod.async_setup()
    return SimpleNamespace(w=w, prod=prod, cal=cal, heard=heard, intervals=intervals)


def gps(r, m, eid=GPS):
    r.w.set_state(eid, "not_home", {"source_type": "gps", "latitude": lat_at(m),
                                    "longitude": HOME[1]})


@pytest.mark.asyncio
async def test_registry_resolution_maps_trackers_and_in_car_by_device():
    r = await rig()
    res = r.prod.resolve(P)
    assert res == {"gps": [GPS], "ble": [BLE], "in_car": [CAR], "car_bt": []}


@pytest.mark.asyncio
async def test_icloud3_on_the_ha_person_counts_as_gps_now():
    """T1: GARAGE_GPS_SKIPPED_PLATFORMS is empty; an iCloud3 tracker on the
    HA person is a GPS tracker (its 100 m fix makes the person `near`)."""
    r = await rig(trackers=(GPS, IC3, BLE))
    assert r.prod.resolve(P)["gps"] == [GPS, IC3]
    gps(r, 3000)
    assert r.prod.latest(P, DOOR)["signals"]["phone_gps"] == "near"


@pytest.mark.asyncio
async def test_profile_phone_tracker_links_icloud3_inside_ura():
    """B2a: the profile `phone_trackers` field adds a registry-validated
    icloud3 / mobile_app tracker without touching the HA person. A tracker
    of another platform in the field is ignored (no name guessing)."""
    bogus = "device_tracker.oji_tesla"  # a GPS tracker of another platform
    r = await rig(_opts(**_profile(phone_trackers=[IC3, bogus, GPS])))
    r.prod._er_fn().e[bogus] = SimpleNamespace(platform="tesla", device_id="dev_car")
    r.w.seed(bogus, "not_home", {"source_type": "gps", "latitude": lat_at(50),
                                 "longitude": HOME[1]}, T0)
    # GARAGE-ONE-STEP-TURN-ON-1 INV-O1: the explicit list is used verbatim
    # (it replaces the derived set), in its own order.
    assert r.prod.resolve(P)["gps"] == [IC3, GPS]
    # The HA person's tracker list is untouched.
    assert r.w.hass.states.get(P).attributes["device_trackers"] == [GPS, BLE]


@pytest.mark.asyncio
async def test_icloud3_mirroring_the_app_tracker_is_one_source():
    """B0 §0 finding 2: an iCloud3 tracker whose `mobile_app` attribute
    names an app tracker already in the set is dropped (same evidence);
    one that names none (Jaya / Ziri, iCloud only) stays."""
    r = await rig(_opts(**_profile(phone_trackers=[GPS, IC3])), ic3_attrs={"mobile_app": GPS})
    assert r.prod.resolve(P)["gps"] == [GPS]
    r2 = await rig(_opts(**_profile(phone_trackers=[GPS, IC3])),
                   ic3_attrs={"mobile_app": "None"})
    assert r2.prod.resolve(P)["gps"] == [GPS, IC3]


@pytest.mark.asyncio
async def test_icloud3_only_phone_location_scores():
    """The Jaya / Ziri case: no app tracker at all, iCloud3 via the profile
    is the only phone location and it drives the ring."""
    r = await rig(_opts(**_profile(phone_trackers=[IC3])), trackers=(BLE,))
    assert r.prod.resolve(P)["gps"] == [IC3]
    gps(r, 1400, eid=IC3)
    rec = r.prod.get_arrival_confidence(P, DOOR)
    assert rec is not None
    assert r.cal.evals[-1][2]["phone_gps"] == "ring"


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
    r.w.seed(P, "not_home", {"device_trackers": [GPS, BLE], "source": GPS},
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
async def test_resident_outside_the_allowlist_is_still_scored():
    """T10 / INV-C4: the producer scores every resident; the allowlist is
    the ACTING gate in the Security coordinator, not a scoring gate."""
    r = await rig(_opts(security_auto_open_persons=[]))
    assert P in r.prod.persons()
    gps(r, 400)
    assert r.cal.evals and r.cal.evals[-1][0] == P
    assert r.w.calls == []


@pytest.mark.asyncio
async def test_lockout_excluded_person_is_not_a_resident():
    """`security_lockout_excluded_persons` (the one residency rule) removes
    a person from scoring; a person with no GPS tracker is not scored."""
    r = await rig(_opts(security_lockout_excluded_persons=[P]))
    assert P not in r.prod.persons()
    gps(r, 400)
    assert r.cal.evals == []
    r2 = await rig(trackers=(BLE,))
    assert P not in r2.prod.persons()


@pytest.mark.asyncio
async def test_update_refuses_a_non_resident_and_a_person_without_gps():
    """INV-C4 (review C): `update()` itself refuses a person outside
    `persons()`: lockout-excluded, or without a GPS tracker. The tracker
    listeners never fire for them, so the direct call is the anchor."""
    r = await rig(_opts(security_lockout_excluded_persons=[P]))
    gps(r, 400)
    r.prod.update(P)
    assert P not in r.prod._rings and r.cal.evals == [] and r.heard == []
    assert r.prod.get_arrival_confidence(P, DOOR) is None
    r2 = await rig(trackers=(BLE,))
    r2.w.set_state(BLE, "home")
    r2.prod.update(P)
    assert P not in r2.prod._rings and r2.cal.evals == []
    assert r2.prod.get_arrival_confidence(P, DOOR) is None


@pytest.mark.asyncio
async def test_one_ring_id_is_the_episode_hint_on_every_door():
    """INV-C2 (review C): the producer stamps the SAME ring id as
    `episode_hint` on every door's record, so the consumer's
    `person|episode_hint` key spans doors."""
    door2 = "cover.garage_a"
    r = await rig(_opts(security_garage_entities=[DOOR, door2]))
    gps(r, 400)
    rec1 = r.prod.get_arrival_confidence(P, DOOR)
    rec2 = r.prod.get_arrival_confidence(P, door2)
    assert rec1 is not None and rec2 is not None
    assert rec1[1] == rec2[1] == r.prod._rings[P].id
    assert r.prod.latest(P, DOOR)["episode_hint"] == r.prod.latest(P, door2)["episode_hint"]


@pytest.mark.asyncio
async def test_exterior_vehicle_leg_is_a_signal_and_camera_vehicle_is_gone():
    """INV-C1: the exterior leg feeds the score under `exterior_vehicle`;
    the legacy `camera_vehicle` name is no longer in the schema."""
    r = await rig()
    gps(r, 400)
    r.w.set_state(VEH, "on")
    sig = r.prod.latest(P, DOOR)["signals"]
    assert sig["exterior_vehicle"] == "on"
    assert "camera_vehicle" not in sig
    assert "camera_vehicle" not in AA.SIGNAL_SCHEMA
    assert not AA.gate({"exterior_vehicle": "on"}, ("camera_vehicle",))  # fails closed


@pytest.mark.asyncio
async def test_in_car_from_bluetooth_attribute_needs_the_car_name():
    """B2c (INV-C5): an entity carrying `connected_paired_devices` is in-car
    only when a profile `car_bluetooth` name matches; with no names it is
    `off`, never a dependency."""
    bt = "sensor.oji_iphone_bluetooth_connection"
    r = await rig(_opts(person_in_car_entities=[], **_profile(
        in_car_entities=[bt], car_bluetooth=["Tesla", "BMW iX"])))
    r.w.seed(bt, "2 connected", {"connected_paired_devices": ["AirPods", "my bmw ix"]}, T0)
    assert r.prod.resolve(P)["in_car"] == [bt]
    gps(r, 400)
    assert r.prod.latest(P, DOOR)["signals"]["in_car"] == "on"
    r.w.set_state(bt, "1 connected", {"connected_paired_devices": ["AirPods"]})
    assert r.prod.signals(P, DOOR, r.w.now)["in_car"] == "off"
    r2 = await rig(_opts(person_in_car_entities=[], **_profile(in_car_entities=[bt])))
    r2.w.seed(bt, "1 connected", {"connected_paired_devices": ["my bmw ix"]}, T0)
    assert r2.prod.signals(P, DOOR, r2.w.now)["in_car"] == "off"


def test_in_car_on_states_exclude_bluetooth_profiles():
    """GARAGE-ONE-STEP-TURN-ON-1 §4.3: A2DP / HFP are earbuds as often as a
    car (5 of 50 measured A2DP readings were driving); CarPlay stays on.
    Driven through the production reader ``in_car_state_of``."""
    st = lambda v: SimpleNamespace(state=v, attributes={})  # noqa: E731
    assert AA.in_car_state_of(st("Bluetooth A2DP")) == "off"
    assert AA.in_car_state_of(st("Bluetooth HFP")) == "off"
    assert AA.in_car_state_of(st("CarPlay")) == "on"
    assert AA.in_car_state(["bluetooth a2dp"]) == "off"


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
