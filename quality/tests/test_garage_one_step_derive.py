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
        _entry("zo", "iOS", "u_ez"),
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
    return w


def fix(w, eid, m, state, at):
    w.seed(eid, state, {"source_type": "gps", "latitude": lat_at(m), "longitude": HOME[1]}, at)
    w.hass.states.get(eid).last_updated = at


def derive(w, person=P, profile=None, learned=None, ents=None, now=T0, opts=None):
    return GD.derive_person_inputs(
        w.hass, person, profile or {}, opts or w.cm_entry.options, learned or {},
        reg=_Reg(ents or _ents()), now=now)


def producer(w, ents=None, learner=None):
    reg = _Reg(ents or _ents())
    return AA.ArrivalApproachProducer(
        w.hass, now=w.clock, track_state=w.track_state,
        track_interval=lambda h, cb, d: (lambda: None),
        entity_registry=lambda: reg, vehicle_legs=lambda door: [],
        learner=(lambda: learner),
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


def test_user_link_needs_phone_os_and_fix():
    """A phone on the person's own HA login is derived (iOS, has a fix); the
    login's iPad and a never-fixed iPhone are not."""
    w = _world()
    d = derive(w, PE)
    assert d.phones == [ZINNY]
    assert d.phone_via[ZINNY] == GD.SRC_USER_LINK
    assert d.login_person[ZINNY] == PE
    assert EZ_NOFIX in d.unfixed_phones and EZ_NOFIX not in d.phones
    assert f"not_a_phone:{EZ_IPAD}" in d.health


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
    w = _world()
    ents = _ents(**{BT: SimpleNamespace(platform="mobile_app", config_entry_id="i",
                                       unique_id="whi_bluetooth_connection")})
    d = derive(w, ents=ents)
    assert BT not in d.in_car and d.bt_sensors == [BT] and GD.H_CAR_BT_NOT_SET in d.health
    learned = {"car_bt": {"my bmw": {"arr": 2, "home_seen": 0, "home_absent": 3}}}
    d2 = derive(w, ents=ents, learned=learned)
    assert d2.car_bt == ["my bmw"] and d2.car_bt_source == GD.SRC_LEARNED
    assert BT in d2.in_car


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
    assert GD.derive_doors([], both, v(DOOR_B, 2)) == ([DOOR_B], GD.SRC_LEARNED, (2, 2))
    assert GD.derive_doors([], both, v(DOOR_B, 1)) == (both, GD.SRC_ALL, (0, 1))
    # share boundary: 8 of 10 learns, 7 of 10 does not
    assert GD.derive_doors([], both, v(DOOR_A, 2) + v(DOOR_B, 8))[0] == [DOOR_B]
    assert GD.derive_doors([], both, v(DOOR_A, 3) + v(DOOR_B, 7))[0] == both
    # only the last 10 count: 5 old A then 10 B -> B 10/10
    assert GD.derive_doors([], both, v(DOOR_A, 5) + v(DOOR_B, 10))[2] == (10, 10)
    # a learned door no longer configured is dropped (INV-O3)
    assert GD.derive_doors([], [DOOR_A, "cover.c"], v(DOOR_B, 5))[0] == [DOOR_A, "cover.c"]
    # one configured door: nothing to learn
    assert GD.derive_doors([], [DOOR_A], v(DOOR_A, 5))[1] == GD.SRC_ALL


def test_car_bt_contrast_gate():
    """§4.2: connected at 3 arrivals AND seen at home -> candidate only;
    2 arrivals and absent in 3 home samples -> bound; 2 absent -> candidate."""
    b, c = GD.car_bt_binding({
        "fenix 7s": {"arr": 3, "home_seen": 1, "home_absent": 5},
        "my bmw": {"arr": 2, "home_seen": 0, "home_absent": 3},
        "tesla": {"arr": 2, "home_seen": 0, "home_absent": 2},
        "once": {"arr": 1, "home_seen": 0, "home_absent": 9},
    })
    assert b == ["my bmw"] and c == ["fenix 7s", "tesla"]


def test_setup_status_and_line():
    w = _world(opts={"security_garage_entities": [DOOR_A, DOOR_B]})
    d = derive(w, PE)
    # Ezinne: phone via her own login; no in-car app sensor -> asks first
    st = GD.setup_status(d, required=("in_car",))
    assert st == ("asks first", GD.H_NO_IN_CAR)
    line = GD.summary_line(w.hass, d, *st)
    assert "(via Ezinne's HA login)" in line and line.endswith(
        "asks first: no in-car (install the HA app)")
    nobody = GD.DerivedInputs(person="person.kelechi", health=[GD.H_NO_PHONE])
    assert GD.setup_status(nobody, required=()) == ("cannot", GD.H_NO_PHONE)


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


@pytest.mark.asyncio
async def test_door_vote_resident_only_and_unambiguous():
    """§4.1 through the REAL hooks (`_on_person_state` -> note_home_edge,
    `_on_door_state` -> note_manual_open): one resident edge + one door's
    manual open = one vote; two such arrivals learn the door."""
    r = await _ctrl()
    r.w.seed(D4.DOOR_A, "closed", {"device_class": "garage"}, D4.LONG_AGO)
    _arrive(r)
    await r.w.advance(119)
    _manual_open(r, D4.DOOR)  # edge 119 s before the open: paired
    assert r.ao._door_votes[D4.P] == [[D4.DOOR, r.w.now.isoformat()]]
    assert r.ao.effective_doors(D4.P) == [D4.DOOR, D4.DOOR_A]  # 1 vote: not learned
    r.w.set_state(D4.DOOR, "closed")
    r.w.set_state(D4.P, "not_home")
    await r.w.advance(600)
    _manual_open(r, D4.DOOR)  # open first, edge 30 s later: paired
    await r.w.advance(30)
    _arrive(r)
    assert len(r.ao._door_votes[D4.P]) == 2
    assert r.ao.effective_doors(D4.P) == [D4.DOOR]  # learned (2/2)
    assert r.store.data["door_votes"][D4.P][-1][0] == D4.DOOR  # persisted


@pytest.mark.asyncio
async def test_door_vote_window_boundaries():
    r = await _ctrl()
    _arrive(r)
    await r.w.advance(121)  # 121 s: outside the 120 s edge-before-open window
    _manual_open(r, D4.DOOR)
    assert not r.ao._door_votes.get(D4.P)
    r.w.set_state(D4.DOOR, "closed")
    r.w.set_state(D4.P, "not_home")
    await r.w.advance(600)
    _manual_open(r, D4.DOOR)
    await r.w.advance(31)  # 31 s: outside the 30 s open-before-edge window
    _arrive(r)
    assert not r.ao._door_votes.get(D4.P)


@pytest.mark.asyncio
async def test_door_vote_two_residents_or_two_doors_no_vote():
    r = await _ctrl()
    now = r.w.now
    r.ao.note_home_edge(D4.P, now)
    r.ao.note_home_edge("person.ada", now)  # a second resident in the window
    r.ao.note_manual_open(D4.DOOR, now + timedelta(seconds=5))
    assert not r.ao._door_votes.get(D4.P) and not r.ao._door_votes.get("person.ada")
    # A vote cast, then a second resident pairs with the same open: retracted.
    t = now + timedelta(hours=1)
    r.ao.note_home_edge(D4.P, t)
    r.ao.note_manual_open(D4.DOOR, t + timedelta(seconds=1))
    assert r.ao._door_votes[D4.P] == [[D4.DOOR, (t + timedelta(seconds=1)).isoformat()]]
    r.ao.note_home_edge("person.ada", t + timedelta(seconds=10))
    assert r.ao._door_votes[D4.P] == []
    # Two doors opened in the window: no vote.
    t2 = now + timedelta(hours=2)
    r.ao.note_home_edge(D4.P, t2)
    r.ao.note_manual_open(D4.DOOR_A, t2)
    r.ao.note_manual_open(D4.DOOR, t2 + timedelta(seconds=2))
    assert r.ao._door_votes[D4.P] == []


@pytest.mark.asyncio
async def test_door_vote_excluded_person_is_not_a_resident():
    """A person in the lockout excluded list is not a resident: no vote."""
    r = await _ctrl()
    r.ao._cfg = lambda: {**D4._opts(), "security_lockout_excluded_persons": [D4.P]}
    r.ao.note_home_edge(D4.P, r.w.now)
    r.ao.note_manual_open(D4.DOOR, r.w.now)
    assert not r.ao._door_votes.get(D4.P)


@pytest.mark.asyncio
async def test_door_vote_skips_stale_source_edge():
    """An iPad blip (person `-> home` while its `source` tracker did not
    change, presence ledger #33) casts no vote."""
    r = await _ctrl()
    r.w.seed("device_tracker.oji_ipad", "home", {}, D4.LONG_AGO)
    _arrive(r, src="device_tracker.oji_ipad")
    _manual_open(r, D4.DOOR)
    assert not r.ao._door_votes.get(D4.P)


@pytest.mark.asyncio
async def test_store_additive_load():
    """New fields load from the Store (no version bump); an old payload
    without them loads; a malformed field loads empty, opens stay allowed."""
    st = D4._Store(data={"opened": {}, "door_votes": {D4.P: [[D4.DOOR, "x"], [D4.DOOR, "y"]]},
                         "phones_seen": {D4.P: {IPHONE: T0.isoformat()}},
                         "car_bt": {D4.P: {"bmw": {"arr": 2, "home_seen": 0,
                                                    "home_absent": 3}}},
                         "setup_paged": {D4.P: {"no_phone": T0.isoformat()}}})
    r = await _ctrl(store=st)
    assert r.ao._store_ok
    assert r.ao.effective_doors(D4.P) == [D4.DOOR]
    assert r.ao.learned_for(D4.P)["phones_seen"] == {IPHONE: T0.isoformat()}
    assert r.ao.learned_for(D4.P)["car_bt"]["bmw"]["home_absent"] == 3
    r2 = await _ctrl(store=D4._Store(data={"opened": {}}))
    assert r2.ao._store_ok and r2.ao.learned_for(D4.P)["door_votes"] == []
    r3 = await _ctrl(store=D4._Store(data={"opened": {}, "door_votes": "garbage"}))
    assert r3.ao._store_ok and r3.ao._door_votes == {}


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
async def test_car_bt_learning_wire_in_and_home_contrast():
    """A voted arrival counts the BT names connected then; the tick's home
    sample (one per hour) counts present / absent."""
    r = await _ctrl()

    class _Prod(D4._Producer):
        def derived(self, p):
            return GD.DerivedInputs(person=p, phones=[IPHONE], bt_sensors=[BT])

    prod = _Prod()
    r.w.hass.data[const.DOMAIN]["arrival_approach"] = prod
    r.w.seed(BT, "2", {"connected_paired_devices": ["AA (My BMW)", "BB (Fenix 7S)"]}, T0)
    _arrive(r)
    _manual_open(r, D4.DOOR)
    c = r.ao._car_bt[D4.P]
    assert c["aa (my bmw)"]["arr"] == 1 and c["bb (fenix 7s)"]["arr"] == 1
    r.w.seed(BT, "1", {"connected_paired_devices": ["BB (Fenix 7S)"]}, T0)
    await r.w.advance(301)  # past the 300 s arriving window
    r.ao.tick(r.w.now)
    assert c["aa (my bmw)"]["home_absent"] == 1 and c["bb (fenix 7s)"]["home_seen"] == 1
    await r.w.advance(3599)
    r.ao.tick(r.w.now)  # inside the hour: no second sample
    assert c["aa (my bmw)"]["home_absent"] == 1
    await r.w.advance(1)
    r.ao.tick(r.w.now)
    assert c["aa (my bmw)"]["home_absent"] == 2
