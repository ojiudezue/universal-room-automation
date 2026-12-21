"""GARAGE-ONE-STEP-TURN-ON-1 D1: the one derivation resolver (garage_derive)
and its wire-ins (PLANNING_garage_one_step_turn_on.md §7 D1, INV-O1..O5).

Drives the REAL derivation, the REAL ArrivalApproachProducer (phone set and
phone_gps) and the REAL AutoOpenController (door votes, car-BT learning,
sticky phones, Store) on the lockout World harness with fake REGISTRIES:
phones are told apart by their mobile_app config entry `os_name`, app
sensors by the HA unique_id suffix, iCloud3 trackers by their device
identifier. Never by an entity-id or name string. Boundaries are literals.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from _lockout_harness import TZ, FakeEntry, World, load

const = load("const")
AA = load("arrival_approach")
GD = load("garage_derive")

T0 = datetime(2026, 12, 21, 17, 0, 0, tzinfo=TZ)
BOOT = T0 - timedelta(days=30)  # seeded fixes are live reports, not restored
HOME = (30.0, -97.0)
M_PER_DEG_LAT = 111194.93
P = "person.oji"
PE = "person.ezinne"
IPHONE = "device_tracker.oji_iphone"
IPHONE2 = "device_tracker.oji_spare_iphone"
IPAD = "device_tracker.oji_ipad"
MAC = "device_tracker.oji_mac"
ZINNY = "device_tracker.zinny_s_iphone_15"
EZ_IPAD = "device_tracker.ezinne_ipad"
EZ_NOFIX = "device_tracker.ezinne_old_iphone"
AUDIO = "sensor.oji_iphone_audio_output"
AUDIO_LOOKALIKE = "sensor.oji_iphone_audio_output_2"
IPAD_AUDIO = "sensor.oji_ipad_audio_output"
LOCPERM = "sensor.oji_iphone_location_permission"
BT = "sensor.oji_iphone_bluetooth_connection"
DOOR_A = "cover.ratgdo_garage_a"
VULPO = "device_tracker.vulpo_e8418d"
VULPO_AUDIO = "sensor.vulpo_e8418d_audio_output"
DOOR_B = "cover.konnected_garage_b"


def lat_at(m):
    return HOME[0] + m / M_PER_DEG_LAT


class _Reg:
    def __init__(self, e):
        self.e = e
        for k, v in e.items():
            v.entity_id = k
            for attr in ("config_entry_id", "unique_id", "disabled_by", "device_id"):
                if not hasattr(v, attr):
                    setattr(v, attr, None)

    @property
    def entities(self):
        return self.e

    def async_get(self, k):
        return self.e.get(k)


class _DevReg:
    def __init__(self, d):
        self.d = d

    def async_get(self, k):
        return self.d.get(k)


def _entry(entry_id, os_name, user_id):
    e = FakeEntry({"os_name": os_name, "user_id": user_id, "webhook_id": f"wh{entry_id}"},
                  {}, entry_id=entry_id)
    e.domain = "mobile_app"
    return e


def _ents(**extra):
    e = {
        IPHONE: SimpleNamespace(platform="mobile_app", config_entry_id="i", device_id="d_i"),
        IPHONE2: SimpleNamespace(platform="mobile_app", config_entry_id="i2", device_id="d_i2"),
        IPAD: SimpleNamespace(platform="mobile_app", config_entry_id="p", device_id="d_p"),
        MAC: SimpleNamespace(platform="mobile_app", config_entry_id="m", device_id="d_m"),
        ZINNY: SimpleNamespace(platform="mobile_app", config_entry_id="z", device_id="d_z"),
        EZ_IPAD: SimpleNamespace(platform="mobile_app", config_entry_id="zp", device_id="d_zp"),
        EZ_NOFIX: SimpleNamespace(platform="mobile_app", config_entry_id="zo", device_id="d_zo"),
        AUDIO: SimpleNamespace(platform="mobile_app", config_entry_id="i",
                               unique_id="whi_iphone-audio-output"),
        AUDIO_LOOKALIKE: SimpleNamespace(platform="mobile_app", config_entry_id="i",
                                         unique_id="whi_battery-level"),
        IPAD_AUDIO: SimpleNamespace(platform="mobile_app", config_entry_id="p",
                                    unique_id="whp_iphone-audio-output"),
        LOCPERM: SimpleNamespace(platform="mobile_app", config_entry_id="i",
                                 unique_id="whi_location-permission"),
        VULPO: SimpleNamespace(platform="mobile_app", config_entry_id="v", device_id="d_v"),
        VULPO_AUDIO: SimpleNamespace(platform="mobile_app", config_entry_id="v",
                                     device_id="d_v", unique_id="whv_iphone-audio-output"),
    }
    e.update(extra)
    return e


def _world(opts=None, trackers=(IPHONE, IPAD, MAC)):
    w = World(T0, opts or {"security_garage_entities": [DOOR_A]},
              entry_type=const.ENTRY_TYPE_COORDINATOR_MANAGER)
    w.hass.config = SimpleNamespace(latitude=HOME[0], longitude=HOME[1])
    w.extra_entries.extend([
        _entry("i", "iOS", "u_oji"), _entry("i2", "iOS", None),
        _entry("p", "iPadOS", "u_oji"), _entry("m", "macOS", "u_oji"),
        _entry("z", "iOS", "u_ez"), _entry("zp", "iPadOS", "u_ez"),
        _entry("zo", "iOS", "u_ez"), _entry("v", "iOS", "u_oji"),
    ])
    w.hass.data[const.DOMAIN] = {}
    w.seed(P, "not_home", {"device_trackers": list(trackers), "user_id": "u_oji"},
           T0 - timedelta(hours=3))
    w.seed(PE, "not_home", {"device_trackers": [], "user_id": "u_ez"}, T0 - timedelta(hours=3))
    for eid, m in ((IPHONE, 5000), (IPHONE2, 5000), (IPAD, 0), (MAC, 0), (ZINNY, 4000),
                   (EZ_IPAD, 0)):
        fix(w, eid, m, "home" if m == 0 else "not_home", T0)
    w.seed(EZ_NOFIX, "unknown", {"source_type": "gps"}, T0)
    w.seed(AUDIO, "Bluetooth A2DP", {}, T0)
    w.seed(LOCPERM, "Authorized Always", {}, T0)
    # Vulpo: an iPhone logged in as Oji's HA user, on nobody's person.*.
    fix(w, VULPO, 300, "not_home", T0)
    w.seed(VULPO_AUDIO, "CarPlay", {}, T0)
    return w


def fix(w, eid, m, state, at):
    w.seed(eid, state, {"source_type": "gps", "latitude": lat_at(m), "longitude": HOME[1]}, at)
    w.hass.states.get(eid).last_updated = at


def derive(w, person=P, profile=None, learned=None, ents=None, now=T0, opts=None):
    return GD.derive_person_inputs(
        w.hass, person, profile or {}, opts or w.cm_entry.options, learned or {},
        reg=_Reg(ents or _ents()), now=now, boot_at=BOOT)


def producer(w, ents=None, learner=None):
    reg = _Reg(ents or _ents())
    return AA.ArrivalApproachProducer(
        w.hass, now=w.clock, track_state=w.track_state,
        track_interval=lambda h, cb, d: (lambda: None),
        entity_registry=lambda: reg, vehicle_legs=lambda door: [],
        learner=(lambda: learner), boot_at=BOOT,
    )


# ------------------------------------------------------------- phones


def test_ipad_and_mac_never_phone_gps():
    """INV-O5: the iPad (iPadOS) and the Mac (macOS) on the HA person are not
    phones; the iPad reading `home` 10 min older than the travelling iPhone
    cannot hold the person `home` (develop: home-first said `home`)."""
    w = _world()
    fix(w, IPAD, 0, "home", T0 - timedelta(minutes=10))
    prod = producer(w)
    assert prod.resolve(P)["gps"] == [IPHONE]
    assert prod.signals(P, DOOR_A, T0)["phone_gps"] == "far"
    d = prod.derived(P)
    assert f"not_a_phone:{IPAD}" in d.health and f"not_a_phone:{MAC}" in d.health


def test_phone_gps_freshest_beats_left_at_home(monkeypatch):
    """Two iOS phones (OS filter alone admits both): the one left at home
    reads `home` 30 min ago, the travelling one `not_home` now -> far."""
    w = _world(trackers=(IPHONE2, IPHONE))
    fix(w, IPHONE2, 0, "home", T0 - timedelta(minutes=30))
    fix(w, IPHONE, 5000, "not_home", T0)
    prod = producer(w)
    assert prod.resolve(P)["gps"] == [IPHONE2, IPHONE]
    assert prod.signals(P, DOOR_A, T0)["phone_gps"] == "far"
    # Swap freshness: the at-home phone is the newer reading -> home.
    fix(w, IPHONE2, 0, "home", T0 + timedelta(seconds=1))
    assert prod.signals(P, DOOR_A, T0)["phone_gps"] == "home"


def test_freshest_kill_switch(monkeypatch):
    w = _world(trackers=(IPHONE2, IPHONE))
    fix(w, IPHONE2, 0, "home", T0 - timedelta(minutes=30))
    prod = producer(w)
    monkeypatch.setattr(AA, "GARAGE_PHONE_GPS_FRESHEST_ENABLED", False)
    assert prod.signals(P, DOOR_A, T0)["phone_gps"] == "home"  # old home-first


def test_freshest_unknown_never_beats_real():
    assert GD.freshest_gps_state([("far", T0 - timedelta(hours=1)), ("unknown", T0)]) == "far"
    assert GD.freshest_gps_state([("unknown", T0)]) == "unknown"
    assert GD.freshest_gps_state([("home", T0), ("far", T0)]) == "far"  # tie: later wins


def test_login_phone_is_a_candidate_never_derived():
    """D-HIGH-1: a login is not ownership. Ezinne's iPhone on her HA login
    (not on person.ezinne) is offered as a pick, never derived; her login's
    iPad is not offered (not a phone)."""
    w = _world()
    d = derive(w, PE)
    assert d.phones == [] and d.in_car == []
    assert d.login_candidates == [ZINNY, EZ_NOFIX]
    assert GD.setup_status(d, required=()) == ("cannot", GD.H_PICK_PHONE)
    # Picked: it is hers, with its sensors.
    d2 = derive(w, PE, profile={"phone_trackers": [ZINNY]})
    assert d2.phones == [ZINNY] and d2.login_candidates == [EZ_NOFIX]
    # A tracker another person owns (on their person.*) is never offered.
    w.seed(P, "not_home", {"device_trackers": [IPHONE, EZ_NOFIX], "user_id": "u_oji"}, T0)
    assert derive(w, PE).login_candidates == [ZINNY]


@pytest.mark.asyncio
async def test_vulpo_login_phone_on_carplay_never_opens_for_oji():
    """D-HIGH-1 repro: Oji is far away (his iPhone 5 km out); the Vulpo
    iPhone logged in as Oji's HA user drives up with CarPlay. Neither its
    `near` nor its CarPlay is Oji's evidence, so the auto gate fails."""
    w = _world(trackers=(IPHONE,))
    prod = producer(w)
    res = prod.resolve(P)
    assert res["gps"] == [IPHONE] and VULPO_AUDIO not in res["in_car"]
    sig = prod.signals(P, DOOR_A, T0)
    assert sig["phone_gps"] == "far" and sig["in_car"] != "on"
    assert not AA.gate(sig, ("in_car",))
    # Once the operator picks it for Oji it counts, CarPlay included.
    w.cm_entry.options = {**w.cm_entry.options,
                          "person_profiles": {P: {"phone_trackers": [VULPO]}}}
    res2 = prod.resolve(P)
    assert res2["gps"] == [VULPO] and VULPO_AUDIO in res2["in_car"]


def test_explicit_mobile_phone_sensors_count_only_when_picked():
    w = _world(trackers=(IPHONE,))
    assert VULPO_AUDIO not in derive(w).in_car
    assert VULPO_AUDIO in derive(w, profile={"phone_trackers": [VULPO]}).in_car


def test_phone_sticky_until_stale():
    """A derived phone that lost its fix stays while its last fix is within
    3 days; just past 3 days it drops (health `no_fix`)."""
    w = _world(trackers=(IPHONE,))
    w.seed(IPHONE, "unknown", {"source_type": "gps"}, T0)
    seen = lambda dt: {"phones_seen": {IPHONE: (T0 - dt).isoformat()}}  # noqa: E731
    assert derive(w, learned=seen(timedelta(minutes=20))).phones == [IPHONE]
    assert derive(w, learned=seen(timedelta(days=3) - timedelta(seconds=1))).phones == [IPHONE]
    gone = derive(w, learned=seen(timedelta(days=3) + timedelta(seconds=1)))
    assert gone.phones == [] and GD.H_NO_FIX in gone.health
    assert derive(w).phones == []  # never seen with a fix: not admitted


def test_sticky_wire_in_producer_records_fixes_through_the_learner():
    """The producer's resolve() hands each phone fix to the controller's
    note_phones_seen (the Store), and reads learned_for back."""
    class _L:
        def __init__(self):
            self.noted = []

        def learned_for(self, p):
            return {}

        def note_phones_seen(self, p, fixed):
            self.noted.append((p, dict(fixed)))

    w = _world(trackers=(IPHONE,))
    lr = _L()
    producer(w, learner=lr).resolve(P)
    assert lr.noted == [(P, {IPHONE: T0.isoformat()})]


# ------------------------------------------------------------- iCloud3


def _ic3(name, dtype="iPhone", mode="track", twin=""):
    return {"ic3_devicename": name, "fname": name.split("_")[0].title(),
            "device_type": dtype, "tracking_mode": mode, "mobile_app_device": twin}


def test_icloud3_join_by_device_identifier():
    """The pick joins through the device identifier ("icloud3", name): a
    renamed entity id still resolves; iPads, untracked and mirrored devices
    are not offered."""
    reg = _Reg({
        "device_tracker.renamed_xyz": SimpleNamespace(platform="icloud3", device_id="dj"),
        "device_tracker.ziri_iphone": SimpleNamespace(platform="icloud3", device_id="dz"),
        "device_tracker.jaya_ipad": SimpleNamespace(platform="icloud3", device_id="djp"),
    })
    dev = _DevReg({
        "dj": SimpleNamespace(identifiers={("icloud3", "jaya_iphone")}, model="iPhone 14"),
        "dz": SimpleNamespace(identifiers={("icloud3", "ziri_iphone")}, model="iPhone 13"),
        "djp": SimpleNamespace(identifiers={("icloud3", "jaya_ipad")}, model="iPad"),
    })
    idx = [_ic3("jaya_iphone"), _ic3("ziri_iphone", mode="monitor"), _ic3("jaya_ipad", "iPad")]
    opts = GD.icloud3_pick_options(reg, dev, idx, set())
    assert opts == [{"value": "device_tracker.renamed_xyz", "label": "Jaya (iPhone 14)"}]
    # Already linked in some profile: not offered again.
    assert GD.icloud3_pick_options(reg, dev, idx, {"device_tracker.renamed_xyz"}) == []
    twin = [_ic3("jaya_iphone", twin="mobile_app_jaya")]
    assert GD.icloud3_pick_options(reg, dev, twin, set()) == []


def test_icloud3_never_by_name():
    """An iCloud3 tracker whose entity id / fname match the person is NOT
    derived (no registry path names its owner); an entity whose id names the
    device but whose identifier does not is not offered."""
    jaya = "person.jaya"
    w = _world()
    w.seed(jaya, "not_home", {"device_trackers": [], "user_id": "u_jaya"}, T0)
    ents = _ents(**{"device_tracker.jaya_iphone": SimpleNamespace(
        platform="icloud3", device_id="dj")})
    fix(w, "device_tracker.jaya_iphone", 4000, "not_home", T0)
    d = derive(w, jaya, ents=ents)
    assert d.phones == [] and GD.H_NO_PHONE in d.health
    reg = _Reg({"device_tracker.jaya_iphone": SimpleNamespace(platform="icloud3",
                                                              device_id="dj")})
    dev = _DevReg({"dj": SimpleNamespace(identifiers={("icloud3", "someone_else")})})
    assert GD.icloud3_pick_options(reg, dev, [_ic3("jaya_iphone")], set()) == []


@pytest.mark.asyncio
async def test_icloud3_index_missing_file(tmp_path):
    assert GD.read_icloud3_config(str(tmp_path / "nope")) == []
    bad = tmp_path / "bad"
    bad.write_text("{not json")
    assert GD.read_icloud3_config(str(bad)) == []
    good = tmp_path / "good"
    good.write_text('{"data": {"tracking": {"devices": [{"ic3_devicename": "x"}]}}}')
    assert GD.read_icloud3_config(str(good)) == [{"ic3_devicename": "x"}]
    ran = []

    async def _exec(fn, *a):
        ran.append(fn)
        return fn(*a)

    hass = SimpleNamespace(data={}, config=SimpleNamespace(path=lambda *p: str(good)),
                           async_add_executor_job=_exec)
    assert await GD.async_icloud3_index(hass, T0) == [{"ic3_devicename": "x"}]
    assert ran == [GD.read_icloud3_config]  # the file read runs in the executor
    await GD.async_icloud3_index(hass, T0 + timedelta(seconds=599))
    assert len(ran) == 1  # cached inside the 600 s TTL
    await GD.async_icloud3_index(hass, T0 + timedelta(seconds=600))
    assert len(ran) == 2


# ------------------------------------------------------------- in-car


def test_in_car_by_app_key_only():
    """In-car app sensors come from the phone's config entry by app key (HA
    unique_id suffix): the audio-output key is derived; a look-alike entity
    id with another key is not; the iPad's sensor is not (not a phone)."""
    w = _world()
    d = derive(w)
    assert d.in_car == [AUDIO] and d.in_car_source == GD.SRC_APP_SENSOR
    assert GD.app_key("whi", "whi_iphone-audio-output") == "iphone-audio-output"
    assert GD.app_key("whi", "other_iphone-audio-output") is None


def test_in_car_from_unfixed_phone():
    """Re-review R1: an app sensor counts on a phone with no location fix
    (location gates phone_gps, not in-car); that phone does not join gps."""
    w = _world(trackers=(IPHONE,))
    w.seed(IPHONE, "unknown", {"source_type": "gps"}, T0)
    w.set_state(AUDIO, "CarPlay")
    d = derive(w)
    assert d.phones == [] and d.in_car == [AUDIO]
    assert AA.in_car_state_of(w.hass.states.get(AUDIO)) == "on"


def test_disabled_app_sensor_is_health_item():
    w = _world()
    ents = _ents()
    ents[AUDIO].disabled_by = "integration"
    d = derive(w, ents=ents)
    assert d.in_car == [] and f"in_car_disabled:{AUDIO}" in d.health
    assert GD.setup_status(d, required=("in_car",)) == ("asks first", GD.H_IN_CAR_DISABLED)


def test_location_permission_health():
    w = _world()
    assert GD.H_LOCATION_PERMISSION not in derive(w).health
    w.set_state(LOCPERM, "Authorized When In Use")
    assert GD.H_LOCATION_PERMISSION in derive(w).health


def test_bt_sensor_without_car_bt_not_in_car():
    """Pick only (A-3 / A-4 / D-MED-2): learned names never bind; a fresh
    candidate is offered; the profile name binds."""
    w = _world()
    ents = _ents(**{BT: SimpleNamespace(platform="mobile_app", config_entry_id="i",
                                       unique_id="whi_bluetooth_connection")})
    d = derive(w, ents=ents)
    assert BT not in d.in_car and d.bt_sensors == [BT] and GD.H_CAR_BT_NOT_SET in d.health
    learned = {"car_bt": {"my bmw": {"arr": 9, "at": T0.isoformat()}}}
    d2 = derive(w, ents=ents, learned=learned)
    assert d2.car_bt == [] and d2.car_bt_candidates == ["my bmw"] and BT not in d2.in_car
    d3 = derive(w, ents=ents, learned=learned, profile={"car_bluetooth": ["my bmw"]})
    assert d3.car_bt == ["my bmw"] and BT in d3.in_car and d3.car_bt_candidates == []


def test_explicit_wins_every_field():
    """INV-O1: every non-empty profile field is used verbatim."""
    w = _world(opts={"security_garage_entities": [DOOR_A, DOOR_B]})
    prof = {"phone_trackers": [IPAD], "in_car_entities": ["binary_sensor.x"],
            "car_bluetooth": ["Tesla"], "garage_doors": [DOOR_A]}
    learned = {"door_votes": [[DOOR_B, "t"]] * 5,
               "car_bt": {"bmw": {"arr": 9, "home_seen": 0, "home_absent": 9}}}
    d = derive(w, profile=prof, learned=learned)
    assert d.phones == [IPAD] and d.phones_source == GD.SRC_EXPLICIT
    assert d.in_car == ["binary_sensor.x"] and d.in_car_source == GD.SRC_EXPLICIT
    assert d.car_bt == ["Tesla"] and d.car_bt_source == GD.SRC_EXPLICIT
    assert d.doors == [DOOR_A] and d.doors_source == GD.SRC_EXPLICIT


def test_conf_in_car_list_beats_derived():
    w = _world(opts={"security_garage_entities": [DOOR_A],
                     "person_in_car_entities": {P: ["binary_sensor.carplay_x"]}})
    d = derive(w)
    assert d.in_car == ["binary_sensor.carplay_x"] and d.in_car_source == GD.SRC_EXPLICIT


# ------------------------------------------------------------- doors (pure)


def test_door_learn_thresholds_and_stale():
    both = [DOOR_A, DOOR_B]
    v = lambda door, n: [[door, "t"]] * n  # noqa: E731
    assert GD.derive_doors([DOOR_A], both, v(DOOR_B, 5))[0] == [DOOR_A]
    # D-MED-3: 3 votes learn, 2 do not
    assert GD.derive_doors([], both, v(DOOR_B, 3)) == ([DOOR_B], GD.SRC_LEARNED, (3, 3))
    assert GD.derive_doors([], both, v(DOOR_B, 2)) == (both, GD.SRC_ALL, (0, 2))
    # share boundary: 8 of 10 learns, 7 of 10 does not
    assert GD.derive_doors([], both, v(DOOR_A, 2) + v(DOOR_B, 8))[0] == [DOOR_B]
    assert GD.derive_doors([], both, v(DOOR_A, 3) + v(DOOR_B, 7))[0] == both
    # only the last 10 count: 5 old A then 10 B -> B 10/10
    assert GD.derive_doors([], both, v(DOOR_A, 5) + v(DOOR_B, 10))[2] == (10, 10)
    # a learned door no longer configured is dropped (INV-O3)
    assert GD.derive_doors([], [DOOR_A, "cover.c"], v(DOOR_B, 5))[0] == [DOOR_A, "cover.c"]
    # one configured door: nothing to learn
    assert GD.derive_doors([], [DOOR_A], v(DOOR_A, 5))[1] == GD.SRC_ALL


def test_car_bt_candidates_need_two_arrivals_and_decay_after_30_days():
    at = lambda dt: (T0 - dt).isoformat()  # noqa: E731
    stats = {
        "my bmw": {"arr": 2, "at": at(timedelta(days=30) - timedelta(seconds=1))},
        "old car": {"arr": 9, "at": at(timedelta(days=30) + timedelta(seconds=1))},
        "once": {"arr": 1, "at": at(timedelta(0))},
        "nostamp": {"arr": 5},
    }
    assert GD.car_bt_candidates_of(stats, T0) == ["my bmw"]


def test_setup_status_and_line():
    w = _world(opts={"security_garage_entities": [DOOR_A, DOOR_B]})
    d = derive(w, PE, profile={"phone_trackers": [ZINNY]})
    st = GD.setup_status(d, required=("in_car",))
    assert st == ("asks first", GD.H_NO_IN_CAR)
    line = GD.summary_line(w.hass, d, *st)
    assert f"{ZINNY} (set)" in line and line.endswith(
        "asks first: no in-car (install the HA app)")  # A-7 marker
    nobody = GD.DerivedInputs(person="person.kelechi", health=[GD.H_NO_PHONE])
    assert GD.setup_status(nobody, required=()) == ("cannot", GD.H_NO_PHONE)


def test_explicit_door_not_configured_is_cannot():
    """A-5: the set door is no longer configured -> cannot, not ready."""
    w = _world(opts={"security_garage_entities": [DOOR_A]})
    d = derive(w, profile={"garage_doors": [DOOR_B]})
    assert d.doors == [] and GD.H_DOOR_NOT_CONFIGURED in d.health
    assert GD.setup_status(d, required=()) == ("cannot", GD.H_DOOR_NOT_CONFIGURED)


def test_disabled_permission_sensor_is_unknown_not_a_failure():
    """A-6."""
    w = _world()
    ents = _ents()
    ents[LOCPERM].disabled_by = "user"
    d = derive(w, ents=ents)
    assert GD.H_PERMISSION_UNKNOWN in d.health and GD.H_LOCATION_PERMISSION not in d.health


def test_restored_fix_has_unknown_age_and_sticky_expires():
    """A-1 / B-M3: HA restores a mobile_app tracker's last lat/lon at boot.
    A fix stamped at URA's start is unknown age: the phone stays only on its
    stored stamp, which expires after 3 days ("phone location off")."""
    w = _world(trackers=(IPHONE,))
    boot = T0 - timedelta(days=5)
    restored = lambda: GD.derive_person_inputs(  # noqa: E731
        w.hass, P, {}, w.cm_entry.options,
        {"phones_seen": {IPHONE: (T0 - timedelta(days=4)).isoformat()}},
        reg=_Reg(_ents()), now=T0, boot_at=boot)
    st = w.hass.states.get(IPHONE)
    st.last_reported = boot + timedelta(seconds=300)  # inside the boot grace
    d = restored()
    assert d.phones == [] and GD.H_NO_FIX in d.health and IPHONE not in d.fixed_now
    st.last_reported = boot + timedelta(seconds=301)  # a real report: 5 days old
    d2 = restored()
    assert d2.phones == [] and d2.fixed_now[IPHONE] == st.last_reported.isoformat()
    st.last_reported = T0 - timedelta(days=3) + timedelta(seconds=1)
    assert restored().phones == [IPHONE]


def test_registry_index_used_per_entry():
    """B-L4: app sensors come from HA's per-entry index, one call per entry."""
    w = _world(trackers=(IPHONE,))
    reg = _Reg(_ents())
    calls = []

    class _Idx(dict):
        def get_entries_for_config_entry_id(self, entry_id):
            calls.append(entry_id)
            return [e for e in self.values() if e.config_entry_id == entry_id]

    reg.e = _Idx(reg.e)
    d = GD.derive_person_inputs(w.hass, P, {}, w.cm_entry.options, {}, reg=reg,
                                now=T0, boot_at=BOOT)
    assert AUDIO in d.in_car and calls.count("i") == 1


# ------------------------------------------------ controller (door votes, Store)

import test_garage_auto_open_d4 as D4  # noqa: E402  (REAL coordinator rig)


async def _ctrl(two_doors=True, store=None, extra_person=None):
    opts = D4._opts(security_garage_entities=[D4.DOOR, D4.DOOR_A] if two_doors else [D4.DOOR])
    r = await D4.make(opts, store=store)
    if two_doors:
        r.ctrl._doors = [D4.DOOR, D4.DOOR_A]
    return r


def _arrive(r, person=D4.P, src=None):
    """A real arrival: the person's `source` tracker changes with the edge
    (the harness models a fresh source when none is passed)."""
    r.w.set_state(person, "home", {"source": src} if src else {})


def _manual_open(r, door):
    r.w.set_state(door, "opening")


async def _settle(r, s=120):
    """The vote is decided once the 120 s pairing window has closed, on the
    REAL tick (wire-in: tick -> _finalize_door_votes)."""
    await r.w.advance(s)
    r.ao.tick(r.w.now)


@pytest.mark.asyncio
async def test_door_vote_resident_only_and_unambiguous():
    """§4.1 through the REAL hooks (`_on_person_state` -> note_home_edge,
    `_on_door_state` -> note_manual_open): one resident edge + one door's
    manual open = one vote once the window closes; three learn the door."""
    r = await _ctrl()
    r.w.seed(D4.DOOR_A, "closed", {"device_class": "garage"}, D4.LONG_AGO)
    opens = []
    for k in range(3):
        _arrive(r)
        await r.w.advance(119)
        _manual_open(r, D4.DOOR)  # edge 119 s before the open: paired
        opens.append(r.w.now)
        await r.w.advance(119)
        r.ao.tick(r.w.now)
        assert len(r.ao._door_votes.get(D4.P) or []) == k  # window still open
        await _settle(r, 1)
        assert r.ao._door_votes[D4.P][-1] == [D4.DOOR, opens[-1].isoformat()]
        if k < 2:
            assert r.ao.effective_doors(D4.P) == [D4.DOOR, D4.DOOR_A]  # D-MED-3: < 3
        r.w.set_state(D4.DOOR, "closed")
        r.w.set_state(D4.P, "not_home")
        await r.w.advance(600)
    assert r.ao.effective_doors(D4.P) == [D4.DOOR]  # learned (3/3)
    assert r.store.data["door_votes"][D4.P][-1][0] == D4.DOOR  # persisted


@pytest.mark.asyncio
async def test_door_vote_open_before_edge_window():
    r = await _ctrl()
    _manual_open(r, D4.DOOR)
    await r.w.advance(30)
    _arrive(r)  # open 30 s before the edge: paired
    await _settle(r)
    assert len(r.ao._door_votes[D4.P]) == 1


@pytest.mark.asyncio
async def test_door_vote_window_boundaries():
    r = await _ctrl()
    _arrive(r)
    await r.w.advance(121)  # 121 s: outside the 120 s edge-before-open window
    _manual_open(r, D4.DOOR)
    await _settle(r)
    assert not r.ao._door_votes.get(D4.P)
    r.w.set_state(D4.DOOR, "closed")
    r.w.set_state(D4.P, "not_home")
    await r.w.advance(600)
    _manual_open(r, D4.DOOR)
    await r.w.advance(31)  # 31 s: outside the 30 s open-before-edge window
    _arrive(r)
    await _settle(r)
    assert not r.ao._door_votes.get(D4.P)


@pytest.mark.asyncio
async def test_door_vote_two_residents_or_two_doors_no_vote():
    r = await _ctrl()
    now = r.w.now
    r.ao.note_home_edge(D4.P, now)
    r.ao.note_home_edge("person.ada", now)  # a second resident in the window
    r.ao.note_manual_open(D4.DOOR, now + timedelta(seconds=5))
    r.ao._finalize_door_votes(now + timedelta(seconds=200))
    assert not r.ao._door_votes.get(D4.P) and not r.ao._door_votes.get("person.ada")
    # A late second resident (10 s after the open) still lands before the
    # vote is decided: no vote, nothing to retract.
    t = now + timedelta(hours=1)
    r.ao.note_home_edge(D4.P, t)
    r.ao.note_manual_open(D4.DOOR, t + timedelta(seconds=1))
    r.ao.note_home_edge("person.ada", t + timedelta(seconds=10))
    r.ao._finalize_door_votes(t + timedelta(seconds=200))
    assert not r.ao._door_votes.get(D4.P)
    # Two doors opened in the window: no vote.
    t2 = now + timedelta(hours=2)
    r.ao.note_home_edge(D4.P, t2)
    r.ao.note_manual_open(D4.DOOR_A, t2)
    r.ao.note_manual_open(D4.DOOR, t2 + timedelta(seconds=2))
    r.ao._finalize_door_votes(t2 + timedelta(seconds=200))
    assert not r.ao._door_votes.get(D4.P)


@pytest.mark.asyncio
async def test_door_vote_excluded_person_is_not_a_resident():
    """A person in the lockout excluded list is not a resident: no vote."""
    r = await _ctrl()
    r.ao._cfg = lambda: {**D4._opts(), "security_lockout_excluded_persons": [D4.P]}
    r.ao.note_home_edge(D4.P, r.w.now)
    r.ao.note_manual_open(D4.DOOR, r.w.now)
    r.ao._finalize_door_votes(r.w.now + timedelta(seconds=200))
    assert not r.ao._door_votes.get(D4.P)


@pytest.mark.asyncio
async def test_door_vote_skips_stale_source_edge():
    """An iPad blip (person `-> home` while its `source` tracker did not
    change, presence ledger #33) casts no vote."""
    r = await _ctrl()
    r.w.seed("device_tracker.oji_ipad", "home", {}, D4.LONG_AGO)
    _arrive(r, src="device_tracker.oji_ipad")
    _manual_open(r, D4.DOOR)
    await _settle(r)
    assert not r.ao._door_votes.get(D4.P)


@pytest.mark.asyncio
async def test_stale_edge_of_another_resident_makes_the_open_ambiguous():
    """D-MED-3 repro: Ezinne's stale-source edge is excluded, so only Oji's
    edge would remain. The eligible set changed by excluding a stale signal:
    not a vote."""
    r = await _ctrl()
    now = r.w.now
    r.ao._edge_is_stale = lambda p: p == "person.ada"
    r.ao.note_home_edge("person.ada", now)
    r.ao.note_home_edge(D4.P, now + timedelta(seconds=5))
    r.ao.note_manual_open(D4.DOOR, now + timedelta(seconds=10))
    r.ao._finalize_door_votes(now + timedelta(seconds=200))
    assert not any(r.ao._door_votes.values())  # nobody's vote
    # Control: the same arrival without the stale edge is a vote.
    t = now + timedelta(hours=1)
    r.ao.note_home_edge(D4.P, t + timedelta(seconds=5))
    r.ao.note_manual_open(D4.DOOR, t + timedelta(seconds=10))
    r.ao._finalize_door_votes(t + timedelta(seconds=200))
    assert len(r.ao._door_votes.get(D4.P) or []) == 1


@pytest.mark.asyncio
async def test_restart_inside_the_window_loses_the_pending_vote_never_freezes_one():
    """D-MED-3: a vote is cast only after the window closes, so a restart in
    the window drops it (pending is RAM) and a cast vote is never retracted."""
    st = D4._Store(data={"opened": {}})
    r = await _ctrl(store=st)
    now = r.w.now
    r.ao.note_home_edge(D4.P, now)
    r.ao.note_manual_open(D4.DOOR, now + timedelta(seconds=5))
    assert not r.ao._door_votes.get(D4.P)  # undecided inside the window
    r2 = await _ctrl(store=D4._Store(data=dict(st.data or {"opened": {}})))
    r2.ao._finalize_door_votes(now + timedelta(seconds=200))
    assert not r2.ao._door_votes.get(D4.P)


@pytest.mark.asyncio
async def test_store_additive_load():
    """New fields load from the Store (no version bump); an old payload
    without them loads; a malformed field loads empty, opens stay allowed.
    B-L1: the last stored vote seeds the trip-wire clock."""
    v = [[D4.DOOR, (T0 - timedelta(days=k)).isoformat()] for k in (3, 2, 1)]
    st = D4._Store(data={"opened": {}, "door_votes": {D4.P: v},
                         "phones_seen": {D4.P: {IPHONE: T0.isoformat()}},
                         "car_bt": {D4.P: {"bmw": {"arr": 2, "at": T0.isoformat()}}},
                         "setup_paged": {D4.P: {"no_phone": T0.isoformat()}}})
    r = await _ctrl(store=st)
    assert r.ao._store_ok
    assert r.ao.effective_doors(D4.P) == [D4.DOOR]
    assert r.ao._door_vote_at[D4.P] == T0 - timedelta(days=1)
    assert r.ao.learned_for(D4.P)["phones_seen"] == {IPHONE: T0.isoformat()}
    assert r.ao.learned_for(D4.P)["car_bt"]["bmw"] == {"arr": 2, "at": T0.isoformat()}
    r2 = await _ctrl(store=D4._Store(data={"opened": {}}))
    assert r2.ao._store_ok and r2.ao.learned_for(D4.P)["door_votes"] == []
    r3 = await _ctrl(store=D4._Store(data={"opened": {}, "door_votes": "garbage"}))
    assert r3.ao._store_ok and r3.ao._door_votes == {}


@pytest.mark.asyncio
async def test_save_soon_fails_closed_on_an_unreadable_store():
    """B-M1: a failed Store load is never overwritten by a learned save."""
    st = D4._Store(fail_load=True)
    r = await _ctrl(store=st)
    assert not r.ao._store_ok and st.data is None
    r.ao.note_phones_seen(D4.P, {IPHONE: T0.isoformat()})
    await r.w.advance(5)
    assert st.data is None  # nothing written over the unreadable payload


@pytest.mark.asyncio
async def test_note_phones_seen_saves_only_new_or_aged_stamps():
    r = await _ctrl()
    saves = []
    r.ao._save_soon = lambda: saves.append(1)
    r.ao.note_phones_seen(D4.P, {IPHONE: T0.isoformat()})
    r.ao.note_phones_seen(D4.P, {IPHONE: (T0 + timedelta(seconds=599)).isoformat()})
    assert len(saves) == 1
    r.ao.note_phones_seen(D4.P, {IPHONE: (T0 + timedelta(seconds=600)).isoformat()})
    assert len(saves) == 2


@pytest.mark.asyncio
async def test_car_bt_learning_counts_voted_arrivals_and_decays():
    """A voted arrival counts and stamps the BT names connected then (pick
    candidates only); a name unseen for 30 days is dropped at the next vote."""
    r = await _ctrl()

    class _Prod(D4._Producer):
        def derived(self, p):
            return GD.DerivedInputs(person=p, phones=[IPHONE], bt_sensors=[BT])

    r.w.hass.data[const.DOMAIN]["arrival_approach"] = _Prod()
    r.w.seed(BT, "2", {"connected_paired_devices": ["AA (My BMW)", "BB (Fenix 7S)"]}, T0)
    r.ao._car_bt[D4.P] = {"old": {"arr": 5, "at": (T0 - timedelta(days=31)).isoformat()}}
    _arrive(r)
    _manual_open(r, D4.DOOR)
    await _settle(r)
    c = r.ao._car_bt[D4.P]
    assert c["aa (my bmw)"] == {"arr": 1, "at": r.w.now.isoformat()}
    assert c["bb (fenix 7s)"]["arr"] == 1 and "old" not in c


def test_producer_hands_its_boot_instant_to_the_derivation(monkeypatch):
    """A-1: the producer's own start (not the module import) bounds the
    restored-state grace."""
    w = _world(trackers=(IPHONE,))
    monkeypatch.setattr(GD, "_BOOT_AT", T0 - timedelta(days=60))
    w.hass.states.get(IPHONE).last_reported = T0 - timedelta(hours=1)
    reg = _Reg(_ents())
    prod = AA.ArrivalApproachProducer(
        w.hass, now=w.clock, track_state=w.track_state,
        track_interval=lambda h, cb, d: (lambda: None),
        entity_registry=lambda: reg, vehicle_legs=lambda door: [],
        learner=(lambda: None), boot_at=T0 - timedelta(hours=1) - timedelta(seconds=300),
    )
    assert prod.resolve(P)["gps"] == []  # stamped inside the producer's grace


def test_derived_is_a_pure_read():
    """B-L3: derived() never resolves (no learner note, no Store write)."""
    class _L:
        noted = []

        def learned_for(self, p):
            return {}

        def note_phones_seen(self, p, fixed):
            self.noted.append(p)

    w = _world(trackers=(IPHONE,))
    lr = _L()
    prod = producer(w, learner=lr)
    assert prod.derived(P) is None and lr.noted == []
    prod.resolve(P)
    assert prod.derived(P).phones == [IPHONE]
