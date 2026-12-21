"""GARAGE-ARRIVE-DEPART-AUTO-1 D4 auto-open + operator amendment (ask prompt,
"I'm arriving" fail-safe) + review fixes (a) chatter exemption, (b) opener
Closing Delay, (c) departure skips only the manual hold-off.

Drives the REAL SecurityCoordinator, GarageAutoController (the one command
helper) and AutoOpenController with the REAL DecisionCalibrator on the lockout
World harness (injected clock / timers / trackers, recording services, fake
registries). The arrival producer is a stub that returns a chosen record, so
each gate is tested on its own. Assertions are on recorded ``cover.*`` calls,
the store write order and calibrator labels. Boundaries are literals.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from _lockout_harness import TZ, FakeEntry, World, load, settle

const = load("const")
sec = load("domain_coordinators.security")
GA = load("domain_coordinators.security_garage_auto")
DC = load("domain_coordinators.decision_calibration")
AA = load("arrival_approach")
NM_MOD = load("domain_coordinators.notification_manager")

DOOR = "cover.ratgdo_garage_b"
DOOR_A = "cover.konnected_garage_a"
MOT = "binary_sensor.garage_b_motion"
PRES = "binary_sensor.garage_b_presence"
CONFIRM = "binary_sensor.garage_hallway_occupancy"
LOCK = "lock.garage_b_entry"
DELAY = "number.ratgdo_garage_b_closing_delay"
P = "person.oji"
T0 = datetime(2026, 12, 20, 17, 0, 0, tzinfo=TZ)
LONG_AGO = T0 - timedelta(hours=2)
BLACKOUT = 900
IN = {"phone_gps": "near", "in_car": "on", "house_ble": "home", "exterior_vehicle": "off"}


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
    def __init__(self, data=None, fail_load=False, fail_save=False, world=None, on_save=None):
        self.data = data
        self.fail_load = fail_load
        self.fail_save = fail_save
        self.saves = []
        self.w = world
        self.on_save = on_save

    async def async_load(self):
        if self.fail_load:
            raise OSError("x")
        return self.data

    async def async_save(self, data):
        if self.fail_save:
            raise OSError("disk")
        self.saves.append(len(self.w.calls) if self.w else 0)
        self.data = data
        if self.on_save:
            self.on_save()

    def async_delay_save(self, fn, delay):
        self.data = fn()


class _CalStore:
    def __init__(self):
        self.data = None

    async def async_load(self):
        return None

    def async_delay_save(self, fn, delay):
        self.data = fn()


class _Producer:
    def __init__(self):
        self.recs = {}
        self.last_eval_at = None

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
    o = {"security_garage_entities": [DOOR], "security_coordinator_enabled": True,
         "security_auto_open_persons": [P], "garage_manual_open_holdoff_min": 0,
         "garage_confirm_entities": [CONFIRM]}
    o.update(over)
    return o


async def make(opts=None, store=None, delay=None, door_entities_extra=()):
    w = World(T0, opts if opts is not None else _opts(),
              entry_type=const.ENTRY_TYPE_COORDINATOR_MANAGER)
    w.extra_entries.append(FakeEntry(
        {"entry_type": "room", "room_name": "gb", "area_id": "garage_b",
         "motion_sensors": [MOT], "presence_sensors": [PRES], "room_cameras": []},
        {}, entry_id="room_gb"))
    nm = _NM()
    cal = DC.DecisionCalibrator(w.hass, store=_CalStore(), notify=lambda **k: None,
                                track_state=w.track_state, states_get=w.hass.states.get)
    await cal.async_load()
    prod = _Producer()
    w.hass.data[const.DOMAIN] = {
        "coordinator_manager": SimpleNamespace(house_state="home_day"),
        "notification_manager": nm, "decision_calibrator": cal,
        "arrival_approach": prod,
    }
    ents = {
        DOOR: SimpleNamespace(platform="esphome", area_id="garage_b", device_id="dev_b"),
        DOOR_A: SimpleNamespace(platform="esphome", area_id="garage_a", device_id="dev_a"),
        LOCK: SimpleNamespace(platform="zwave_js", device_id="dev_b"),
    }
    devs = {"dev_b": SimpleNamespace(area_id="garage_b"),
            "dev_a": SimpleNamespace(area_id="garage_a")}
    dev_entities = {"dev_b": [SimpleNamespace(entity_id=DELAY, domain="number",
                                              original_name="Closing Delay"),
                              *door_entities_extra]}
    w.seed(DOOR, "closed", {"device_class": "garage"}, LONG_AGO)
    w.seed(MOT, "off", {}, LONG_AGO)
    w.seed(PRES, "off", {}, LONG_AGO)
    w.seed(CONFIRM, "off", {}, LONG_AGO)
    w.seed(P, "not_home", {"source": "device_tracker.p"}, LONG_AGO)
    w.seed("device_tracker.p", "not_home", {}, LONG_AGO)
    if delay is not None:
        w.seed(DELAY, str(delay), {}, LONG_AGO)

    def _hook(domain, service, eid):
        if domain == "cover" and service == "close_cover":
            w.set_state(eid, "closing")
        if domain == "cover" and service == "open_cover":
            w.set_state(eid, "opening")

    w.call_hooks.append(_hook)
    sc = sec.SecurityCoordinator(w.hass, lock_entities=[], garage_entities=[DOOR])
    sc.compliance_tracker = None
    intervals = []
    st = store or _Store(world=w)
    if st.w is None:
        st.w = w
    ctrl = GA.GarageAutoController(
        w.hass, sc, now=w.clock, call_later=w.call_later, track_state=w.track_state,
        track_interval=lambda h, cb, d: (intervals.append(cb), lambda: None)[1],
        entity_registry=lambda: _Reg(ents), device_registry=lambda: _Reg(devs),
        camera_legs=lambda cams: ([], []),
        device_entities=lambda did: dev_entities.get(did, []),
        auto_open_store=st,
    )
    sc._garage_auto = ctrl
    w.hass.data[const.DOMAIN]["coordinator_manager"] = SimpleNamespace(
        house_state="home_day", coordinators={"security": sc})
    await ctrl.async_setup()
    return SimpleNamespace(w=w, sc=sc, ctrl=ctrl, ao=ctrl.auto_open, nm=nm, cal=cal,
                           prod=prod, store=st, ents=ents)


def graduate(r, t=0.6, tv=None):
    d = r.cal._decisions["garage_open"]
    d.state = "graduated"
    d.threshold = t
    return d.table_version


def opens(w):
    return [c[2] for c in w.calls if c[0] == "cover" and c[1] == "open_cover"]


def closes(w):
    return [c[2] for c in w.calls if c[0] == "cover" and c[1] == "close_cover"]


async def ready(r, score=0.7, signals=None, t=0.6):
    tv = graduate(r, t)
    await r.w.advance(BLACKOUT)
    r.prod.set(P, DOOR, score, signals, tv=tv)
    return tv


async def consider(r):
    out = await r.ao.async_consider(P, DOOR)
    await settle()
    return out


def house(r, state):
    r.w.hass.data[const.DOMAIN]["coordinator_manager"].house_state = state


# ------------------------------------------------------------- auto-open


@pytest.mark.asyncio
async def test_registers_garage_open_with_the_calibrator():
    r = await make()
    res = r.cal.result("garage_open")
    assert res.state == "training" and res.table_version == 1


@pytest.mark.asyncio
async def test_auto_open_fires_through_the_helper_write_ahead_first():
    r = await make()
    await ready(r)
    assert await consider(r) == "sent"
    assert opens(r.w) == [DOOR]
    assert r.store.saves == [0]  # saved before the service call was recorded
    assert r.ctrl.ledger[-1]["service"] == "open_cover"
    assert r.ctrl.last_decision["reason"] == "auto_open_auto"
    ep = r.cal.latest_episode("garage_open", P, DOOR)
    assert ep["acted"] is True


@pytest.mark.asyncio
async def test_listener_wire_in_drives_consider():
    r = await make()
    await ready(r)
    listeners = r.w.hass.data[const.DOMAIN]["arrival_confidence_listeners"]
    assert len(listeners) == 1
    listeners[0](P, DOOR)
    await settle()
    assert opens(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_score_boundary():
    r = await make()
    await ready(r, score=0.5999)
    await consider(r)
    assert opens(r.w) == []
    r.prod.set(P, DOOR, 0.60, tv=r.cal.result("garage_open").table_version)
    await consider(r)
    assert opens(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_training_never_auto_opens_even_with_override():
    r = await make(_opts(garage_open_min_confidence=0.3))
    await r.w.advance(BLACKOUT)
    r.prod.set(P, DOOR, 0.99, tv=1)
    await consider(r)
    assert opens(r.w) == []


@pytest.mark.asyncio
async def test_override_replaces_learned_threshold_when_graduated():
    r = await make(_opts(garage_open_min_confidence=0.6))
    await ready(r, score=0.7, t=0.9)
    await consider(r)
    assert opens(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_override_one_requires_certainty():
    r = await make(_opts(garage_open_min_confidence=1.0))
    await ready(r, score=0.999, t=0.5)
    await consider(r)
    assert opens(r.w) == []


@pytest.mark.asyncio
async def test_minimum_signal_in_car_required_by_default():
    r = await make()
    await ready(r, signals={**IN, "in_car": "off"})
    await consider(r)
    assert opens(r.w) == []
    assert "minimum_signal" in r.ctrl.last_decision["blockers"]


@pytest.mark.asyncio
async def test_empty_required_signals_scores_only():
    r = await make(_opts(garage_open_required_signals=[]))
    await ready(r, signals={**IN, "in_car": "off"})
    await consider(r)
    assert opens(r.w) == [DOOR]


@pytest.mark.parametrize("blocker,setup", [
    ("not_allowlisted", lambda r: r.w.cm_entry.options.update(security_auto_open_persons=[])),
    ("house_state", lambda r: house(r, "sleep")),
    ("house_state", lambda r: house(r, "vacation")),
    ("security_alert", lambda r: setattr(r.sc, "_active_alert", True)),
    ("lockout_engaged", lambda r: setattr(r.sc, "_lock_regime", SimpleNamespace(
        reason="away",
        _cfg=lambda: {**r.w.cm_entry.data, **r.w.cm_entry.options}))),
    ("auto_open_disabled", lambda r: r.w.cm_entry.options.update(
        security_auto_open_enabled=False)),
    ("table_version_mismatch", lambda r: r.prod.set(P, DOOR, 0.9, tv=99)),
])
@pytest.mark.asyncio
async def test_each_gate_blocks(blocker, setup):
    r = await make()
    await ready(r)
    setup(r)
    await consider(r)
    assert opens(r.w) == []
    rec = r.prod.latest(P, DOOR)
    assert blocker in r.ao.open_blockers(P, DOOR, "auto", rec, key=None)
    if blocker != "not_allowlisted":  # consider() skips a non-allowlisted person
        assert blocker in r.ctrl.last_decision["blockers"]


@pytest.mark.asyncio
async def test_lockout_entity_on_the_door_device_blocks():
    r = await make(_opts(security_lockout_entities=[LOCK]))
    r.w.seed(LOCK, "locked")
    await ready(r)
    await consider(r)
    assert "lockout_engaged" in r.ctrl.last_decision["blockers"]
    r.w.set_state(LOCK, "unlocked")
    await consider(r)
    assert opens(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_recent_lockdown_blocks_for_30_min():
    r = await make()
    await ready(r)
    await r.ctrl.request_close(DOOR, "lockdown")  # door closed: refused, still stamps
    await r.w.advance(1799)
    r.prod.set(P, DOOR, 0.7, tv=r.cal.result("garage_open").table_version)
    await consider(r)
    assert "recent_lockdown" in r.ctrl.last_decision["blockers"]
    await r.w.advance(1)
    await consider(r)
    assert opens(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_boot_blackout_900s():
    r = await make()
    tv = graduate(r)
    await r.w.advance(899)
    r.prod.set(P, DOOR, 0.9, tv=tv)
    await consider(r)
    assert "boot_blackout" in r.ctrl.last_decision["blockers"]
    await r.w.advance(1)
    await consider(r)
    assert opens(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_store_load_failure_blocks_every_open():
    r = await make(store=_Store(fail_load=True))
    await ready(r)
    await consider(r)
    assert "store_unavailable" in r.ctrl.last_decision["blockers"]
    assert await r.ao.async_im_arriving(P) == "blocked"
    assert opens(r.w) == []


@pytest.mark.asyncio
async def test_write_ahead_failure_means_no_open():
    r = await make(store=_Store(fail_save=True))
    await ready(r)
    await consider(r)
    assert opens(r.w) == []
    assert r.ctrl.last_decision["outcome"] == "store_save_failed"


@pytest.mark.asyncio
async def test_gates_rechecked_after_the_write_ahead_await():
    """INV-G2: the house goes to sleep during the store save."""
    holder = {}
    st = _Store(on_save=lambda: house(holder["r"], "sleep"))
    r = await make(store=st)
    holder["r"] = r
    await ready(r)
    await consider(r)
    assert opens(r.w) == []
    assert "house_state" in r.ctrl.last_decision["blockers"]


@pytest.mark.asyncio
async def test_once_per_episode_and_pending_survives_restart():
    r = await make()
    await ready(r)
    await consider(r)
    r.w.set_state(DOOR, "open")
    await r.w.advance(60)
    r.w.set_state(DOOR, "closing")
    r.w.set_state(DOOR, "closed")
    await r.w.advance(1000)
    await consider(r)
    assert opens(r.w) == [DOOR]
    # Restart with the persisted record: same episode still blocked.
    r2 = await make(store=_Store(data=r.store.data))
    tv = graduate(r2)
    await r2.w.advance(BLACKOUT + 1000)
    r2.prod.set(P, DOOR, 0.9, tv=tv)
    await consider(r2)
    assert "episode_already_opened" in r2.ctrl.last_decision["blockers"]


@pytest.mark.asyncio
async def test_unhealthy_door_refuses_open():
    r = await make()
    await ready(r)
    r.w.set_state(DOOR, "unavailable")
    await consider(r)
    assert opens(r.w) == []


@pytest.mark.asyncio
async def test_observation_mode_logs_would_open():
    r = await make()
    await ready(r)
    r.sc.observation_mode = True
    assert await r.ao.async_consider(P, DOOR) == "observation"
    assert opens(r.w) == []


# ---------------------------------------------- after the open: confirm / no-entry


@pytest.mark.asyncio
async def test_no_entry_closes_at_180s_pages_and_labels_false():
    r = await make()
    await ready(r)
    await consider(r)
    r.w.set_state(DOOR, "open")
    await r.w.advance(179)
    assert closes(r.w) == []
    await r.w.advance(1)
    assert closes(r.w) == [DOOR]
    assert r.ctrl.last_decision["reason"] == "no_entry"
    assert any(p["hazard_type"] == "garage_false_open" for p in r.nm.pages)
    assert r.cal.latest_episode("garage_open", P, DOOR)["label"] == "false"


@pytest.mark.asyncio
async def test_no_entry_respects_occupancy_and_pages():
    r = await make()
    await ready(r)
    await consider(r)
    r.w.set_state(DOOR, "open")
    r.w.set_state(PRES, "on")
    await r.w.advance(180)
    assert closes(r.w) == []
    assert any(p["hazard_type"] == "garage_false_open" for p in r.nm.pages)


@pytest.mark.asyncio
async def test_no_entry_zero_is_off():
    r = await make(_opts(auto_open_no_entry_s=0))
    await ready(r)
    await consider(r)
    r.w.set_state(DOOR, "open")
    await r.w.advance(1000)
    assert closes(r.w) == []


@pytest.mark.asyncio
async def test_confirm_entity_cancels_no_entry_and_labels_hit():
    r = await make()
    await ready(r)
    await consider(r)
    r.w.set_state(DOOR, "open")
    await r.w.advance(60)
    r.w.set_state(CONFIRM, "on")
    await r.w.advance(300)
    assert closes(r.w) == []
    assert r.cal.latest_episode("garage_open", P, DOOR)["label"] == "hit"


@pytest.mark.asyncio
async def test_auto_open_holdoff_blocks_the_sweep_but_not_no_entry():
    r = await make(_opts(auto_open_no_entry_s=0))
    await ready(r)
    await consider(r)
    r.w.set_state(DOOR, "open")
    await r.w.advance(899)
    assert "holdoff" in r.ctrl.close_blockers(DOOR)
    # departure does NOT skip an auto-open hold-off (fix c: manual only)
    assert "holdoff" in r.ctrl.close_blockers(DOOR, departure=True)
    assert "holdoff" not in r.ctrl.close_blockers(DOOR, no_entry=True)


@pytest.mark.asyncio
async def test_departure_skips_only_the_manual_holdoff():
    r = await make(_opts(garage_manual_open_holdoff_min=10))
    r.w.set_state(DOOR, "opening")
    r.w.set_state(DOOR, "open")
    assert r.ctrl._holdoff_kind[DOOR] == "manual"
    assert "holdoff" in r.ctrl.close_blockers(DOOR)
    assert "holdoff" not in r.ctrl.close_blockers(DOOR, departure=True)
    assert "holdoff" in r.ctrl.close_blockers(DOOR, no_entry=True)


# --------------------------------------------------------- ask prompt


@pytest.mark.asyncio
async def test_ask_prompt_band_then_yes_opens_and_labels_hit():
    r = await make()
    await ready(r, score=0.5, t=0.6)  # learned ask = 0.8 x 0.6 = 0.48
    assert await consider(r) == "prompted"
    page = [p for p in r.nm.pages if p["hazard_type"] == "garage_arrival_prompt"][0]
    acts = [a["action"] for a in page["companion_actions"]]
    assert acts == [f"URA_GARAGE_ARRIVE|yes|{P}|{DOOR}", f"URA_GARAGE_ARRIVE|no|{P}|{DOOR}"]
    assert opens(r.w) == []
    assert await consider(r) is None  # once per episode
    r.cal.evaluate("garage_open", P, DOOR, r.w.now, IN, table_version=1,
                   episode_hint="ep1")
    nm_self = SimpleNamespace(hass=r.w.hass)
    NM_MOD.NotificationManager._handle_companion_action(
        nm_self, SimpleNamespace(data={"action": acts[0]}))
    await settle()
    assert opens(r.w) == [DOOR]
    assert r.cal.latest_episode("garage_open", P, DOOR)["label"] == "hit"


@pytest.mark.asyncio
async def test_ask_learned_band_lower_edge():
    r = await make()
    await ready(r, score=0.4799, t=0.6)
    assert await consider(r) is None


@pytest.mark.asyncio
async def test_ask_no_labels_false_alarm_and_never_opens():
    r = await make()
    await ready(r, score=0.5)
    assert await consider(r) == "prompted"
    r.cal.evaluate("garage_open", P, DOOR, r.w.now, IN, table_version=1,
                   episode_hint="ep1")
    assert await r.ao.async_handle_action(f"URA_GARAGE_ARRIVE|no|{P}|{DOOR}") == "labelled_no"
    assert opens(r.w) == []
    assert r.cal.latest_episode("garage_open", P, DOOR)["label"] == "false"


@pytest.mark.asyncio
async def test_ask_zero_is_off():
    r = await make(_opts(garage_ask_min_confidence=0))
    await ready(r, score=0.5)
    assert await consider(r) is None


@pytest.mark.asyncio
async def test_ask_above_open_threshold_is_clamped_below_open():
    """Inverted knobs: ask 0.9 > open 0.6. A-L1: ask clamps to 0.8 x 0.6 =
    0.48 (logged once); auto-open unchanged above the open threshold."""
    r = await make(_opts(garage_ask_min_confidence=0.9))
    await ready(r, score=0.95, t=0.6)
    assert await consider(r) == "sent"
    assert not [p for p in r.nm.pages if p["hazard_type"] == "garage_arrival_prompt"]
    r2 = await make(_opts(garage_ask_min_confidence=0.9))
    await ready(r2, score=0.59, t=0.6)
    assert r2.ao.ask_threshold(r2.cal.result("garage_open")) == pytest.approx(0.48)
    assert await consider(r2) == "prompted"
    r3 = await make(_opts(garage_ask_min_confidence=0.9))
    await ready(r3, score=0.4799, t=0.6)
    assert await consider(r3) is None


@pytest.mark.asyncio
async def test_explicit_ask_prompts_while_training():
    r = await make(_opts(garage_ask_min_confidence=0.3))
    await r.w.advance(BLACKOUT)
    r.prod.set(P, DOOR, 0.4, tv=1)
    assert await consider(r) == "prompted"


@pytest.mark.asyncio
async def test_no_prompt_when_the_house_is_asleep():
    r = await make()
    await ready(r, score=0.5)
    house(r, "sleep")
    assert await consider(r) is None


# ------------------------------------------------------ I'm arriving


@pytest.mark.asyncio
async def test_im_arriving_opens_without_graduation_and_labels_miss():
    r = await make()
    r.prod.set(P, DOOR, 0.1, signals={**IN, "in_car": "off", "house_ble": "away"})
    assert await r.ao.async_im_arriving(P) == "sent"
    assert opens(r.w) == [DOOR]
    assert r.cal.result("garage_open").misses == 1


@pytest.mark.asyncio
async def test_im_arriving_needs_evidence_and_respects_sleep():
    r = await make()
    assert await r.ao.async_im_arriving(P) == "blocked"
    assert "no_evidence" in r.ctrl.last_decision["blockers"]
    r.prod.set(P, DOOR, 0.1)
    house(r, "sleep")
    assert await r.ao.async_im_arriving(P) == "blocked"
    assert opens(r.w) == []


@pytest.mark.asyncio
async def test_im_arriving_button_routes_to_the_controller():
    btn_mod = load("button")
    r = await make()
    r.prod.set(P, DOOR, 0.1)
    btn = btn_mod.GarageImArrivingButton.__new__(btn_mod.GarageImArrivingButton)
    btn.hass = r.w.hass
    btn._person = P
    await btn.async_press()
    assert opens(r.w) == [DOOR]


# ---------------------------------------------- fix (b): closing delay


@pytest.mark.asyncio
async def test_closing_delay_extends_the_readback():
    r = await make(delay=10)
    assert r.ctrl.closing_delay_s(DOOR) == 10.0
    assert r.ctrl.readback_s(DOOR) == 40.0  # 30 s + the opener's 10 s


@pytest.mark.asyncio
async def test_closing_delay_absent_or_bad_is_zero_and_capped():
    r = await make()
    assert r.ctrl.readback_s(DOOR) == 30.0
    r2 = await make(delay="unavailable")
    assert r2.ctrl.closing_delay_s(DOOR) == 0.0
    r3 = await make(delay=9999)
    assert r3.ctrl.closing_delay_s(DOOR) == 300.0


@pytest.mark.asyncio
async def test_closing_delay_name_on_another_device_is_ignored():
    r = await make(delay=10)
    r.ents[DOOR] = SimpleNamespace(platform="esphome", area_id="garage_b", device_id="dev_x")
    assert r.ctrl.closing_delay_s(DOOR) == 0.0


@pytest.mark.asyncio
async def test_readback_fires_after_closing_delay():
    r = await make(delay=10)
    r.w.set_state(DOOR, "opening")
    r.w.set_state(DOOR, "open")
    await r.ctrl.request_close(DOOR, "operator_button", alert=True)
    delays = [t["delay"] for t in r.w.timers if not t["cancelled"]]
    assert 40.0 in delays


# ------------------------------------------------------------- trip-wires


@pytest.mark.asyncio
async def test_d1_tripwire_sweep_closes_without_d1():
    r = await make()
    r.ctrl._sent_closes.extend([("sweep", T0), ("sweep", T0)])
    r.ctrl._tripwire_d1(T0)
    await settle()
    assert any(p["title"] == "Garage auto-close never fires" for p in r.nm.pages)


@pytest.mark.asyncio
async def test_d1_tripwire_quiet_when_d1_closed_one():
    r = await make()
    r.ctrl._sent_closes.extend([("sweep", T0), ("sweep", T0), ("empty_garage", T0)])
    r.ctrl._tripwire_d1(T0)
    await settle()
    assert not any(p["title"] == "Garage auto-close never fires" for p in r.nm.pages)


@pytest.mark.asyncio
async def test_d1_tripwire_runs_from_the_tick_and_sent_closes_are_recorded():
    """Wire-in: a real sweep close lands in the ring and the tick pages."""
    r = await make()
    r.ctrl._sent_closes.extend([("sweep", T0)])
    r.w.set_state(DOOR, "opening")
    r.w.set_state(DOOR, "open")
    await r.w.advance(1300)
    await r.ctrl.request_close(DOOR, "sweep")
    assert r.ctrl._sent_closes[-1][0] == "sweep"
    await r.ctrl.async_tick()
    await settle()
    assert any(p["title"] == "Garage auto-close never fires" for p in r.nm.pages)


@pytest.mark.asyncio
async def test_training_action_routes_to_the_calibrator():
    r = await make()
    nm_self = SimpleNamespace(hass=r.w.hass)
    NM_MOD.NotificationManager._handle_companion_action(
        nm_self, SimpleNamespace(data={"action": "URA_TRAINING|garage_open|off"}))
    assert r.cal.result("garage_open").state == "off"


@pytest.mark.asyncio
async def test_d3_zero_fire_tripwire():
    r = await make()
    now = T0 + timedelta(days=1)
    for i in range(3):
        r.ao.note_manual_open(DOOR, now + timedelta(hours=i))
        r.ao.note_home_edge(P, now + timedelta(hours=i, seconds=10))
    r.ao.tick(now + timedelta(hours=3))
    await settle()
    assert any(p["title"] == "Arrival confidence is silent" for p in r.nm.pages)


@pytest.mark.asyncio
async def test_readiness_nag_after_7_days_without_in_car():
    r = await make()
    r.ao.tick(T0 + timedelta(days=7))
    await settle()
    assert not any(p["title"] == "Garage auto-open not ready" for p in r.nm.pages)
    r.ao.tick(T0 + timedelta(days=7, seconds=1))
    await settle()
    assert any(p["title"] == "Garage auto-open not ready" for p in r.nm.pages)


@pytest.mark.asyncio
async def test_teardown_removes_listener_and_timers():
    r = await make()
    await ready(r)
    await consider(r)
    await r.ctrl.async_teardown()
    assert r.w.hass.data[const.DOMAIN]["arrival_confidence_listeners"] == []
    r.w.set_state(DOOR, "open")
    await r.w.advance(300)
    assert closes(r.w) == []


# ---------------------------------------------------------- options flow


def _sec_step():
    cf = load("config_flow")
    for name in dir(cf):
        obj = getattr(cf, name)
        if isinstance(obj, type) and hasattr(obj, "async_step_coordinator_security"):
            return obj.async_step_coordinator_security
    raise AssertionError("no security step")


class _OptInCal:
    """Training plan §5.6: the first allowlisted person is the opt-in."""

    def __init__(self):
        self.calls = []

    def accept_default(self, did, t, now):
        self.calls.append((did, t))
        return True


def _flat_schema(schema):
    """GARAGE-ONE-STEP-TURN-ON-1: the Security step nests the hand-set garage
    fields in the collapsed ``garage_advanced`` section; flatten it."""
    out = {}
    for k, v in schema.schema.items():
        inner = getattr(v, "schema", None)
        if str(k) == "garage_advanced" and inner is not None:
            out.update(inner.schema)
        else:
            out[k] = v
    return out

def _flow(options=None, cal=None):
    cur = dict(options or {})
    return SimpleNamespace(
        hass=SimpleNamespace(data={const.DOMAIN: {"decision_calibrator": cal}} if cal else {}),
        _config_entry=SimpleNamespace(options=dict(cur)),
        _get_current=lambda k, d=None: cur.get(k, d),
        async_create_entry=lambda title, data: {"type": "create_entry", "data": data},
        async_show_form=lambda step_id, data_schema, errors=None, **_kw: {
            "type": "form", "errors": errors, "schema": data_schema},
    )


@pytest.mark.asyncio
async def test_options_flow_round_trips_the_auto_open_fields():
    step = _sec_step()
    form = await step(_flow())
    flat = _flat_schema(form["schema"])
    keys = {str(k) for k in flat}
    for k in ("security_auto_open_persons", "person_in_car_entities",
              "garage_confirm_entities", "garage_open_required_signals",
              "garage_open_target_false_opens_per_month"):
        assert k in keys
    # default required evidence = in car
    defaults = {str(k): k.default() for k in flat
                if hasattr(k, "default") and callable(k.default)}
    assert defaults["garage_open_required_signals"] == ["in_car"]
    assert defaults["garage_open_target_false_opens_per_month"] == 1.0
    cal = _OptInCal()
    res = await step(_flow(cal=cal), {"security_auto_open_persons": [P],
                                      "garage_open_required_signals": [],
                                      "garage_open_target_false_opens_per_month": 2.0})
    assert res["data"]["security_auto_open_persons"] == [P]
    assert cal.calls == [("garage_open", 0.80)]  # first allowlisted = opt-in
    assert res["data"]["garage_open_required_signals"] == []


# ------------------------------------------------------------- entities


def test_auto_open_numbers_exist_with_their_ranges():
    num = load("number")
    ents = {e.entity_id: e for e in num._build_security_lockout_numbers(
        None, SimpleNamespace(data={}, options={}))}
    exp = {
        "number.ura_garage_open_min_confidence": (0.0, 0.0, 1.0),
        "number.ura_garage_ask_min_confidence": (0.0, 0.0, 1.0),
        "number.ura_auto_open_approach_radius_m": (1500.0, 200.0, 10000.0),
        "number.ura_auto_open_no_entry_s": (180.0, 0.0, 900.0),
    }
    for eid, (val, lo, hi) in exp.items():
        e = ents[eid]
        assert (e.native_value, e.native_min_value, e.native_max_value) == (val, lo, hi)


@pytest.mark.asyncio
async def test_no_entry_number_is_read_live():
    num = load("number")
    r = await make()
    ent = {e.entity_id: e for e in num._build_security_lockout_numbers(None, r.w.cm_entry)}[
        "number.ura_auto_open_no_entry_s"]
    ent.hass = r.w.hass
    ent.async_write_ha_state = lambda: None
    await ent.async_set_native_value(60)
    assert r.ao.no_entry_s() == 60.0


def test_auto_open_switch_exists_default_on():
    sw = load("switch")
    ents = {e.entity_id: e for e in sw._build_security_lockout_switches(
        None, SimpleNamespace(data={}, options={}))}
    assert ents["switch.ura_security_garage_auto_open"].is_on is True


def test_training_buttons_and_sensor_entities():
    btn = load("button")
    b = btn.DecisionTrainingButton(None, SimpleNamespace(data={}, options={}),
                                   "garage_open", "accept")
    assert b.entity_id == "button.ura_training_garage_open_accept"
    a = btn.GarageImArrivingButton(None, SimpleNamespace(data={}, options={}), P)
    assert a.entity_id == "button.ura_garage_im_arriving_oji"


# ------------------------------------------------- per-conjunct anchors


@pytest.mark.asyncio
async def test_recent_open_blocks_a_new_episode_within_900s():
    r = await make()
    tv = await ready(r)
    await consider(r)
    r.w.set_state(DOOR, "open")
    r.w.set_state(DOOR, "closing")
    r.w.set_state(DOOR, "closed")
    await r.w.advance(899)
    r.prod.set(P, DOOR, 0.9, hint="ep2", tv=tv)
    await consider(r)
    assert "recent_open" in r.ctrl.last_decision["blockers"]
    assert opens(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_score_rechecked_live_after_the_write_ahead_await():
    holder = {}
    st = _Store(on_save=lambda: holder["r"].prod.set(
        P, DOOR, 0.1, tv=holder["r"].cal.result("garage_open").table_version))
    r = await make(store=st)
    holder["r"] = r
    await ready(r)
    await consider(r)
    assert opens(r.w) == []
    assert "score_below_threshold" in r.ctrl.last_decision["blockers"]


class _StubCal:
    def __init__(self, state, threshold):
        self.state, self.threshold = state, threshold

    def result(self, did):
        return DC.CalibrationResult(state=self.state, threshold=self.threshold,
                                    table_version=1, lr_table={})

    def register(self, spec, now):
        pass

    def evaluate(self, *a, **k):
        pass

    def note_ura_command(self, *a, **k):
        pass

    def note_outcome(self, *a, **k):
        pass


@pytest.mark.asyncio
async def test_non_acting_state_blocks_even_with_a_threshold():
    """Belt on the seam contract: state wins over a stray threshold."""
    r = await make()
    await r.w.advance(BLACKOUT)
    r.w.hass.data[const.DOMAIN]["decision_calibrator"] = _StubCal("declined", 0.5)
    r.prod.set(P, DOOR, 0.9, tv=1)
    assert "calibrator_declined" in r.ao.open_blockers(P, DOOR, "auto", r.prod.latest(P, DOOR),
                                                       key=None)


@pytest.mark.asyncio
async def test_acting_state_without_threshold_blocks():
    r = await make()
    await r.w.advance(BLACKOUT)
    r.w.hass.data[const.DOMAIN]["decision_calibrator"] = _StubCal("graduated", None)
    r.prod.set(P, DOOR, 0.9, tv=1)
    blockers = r.ao.open_blockers(P, DOOR, "auto", r.prod.latest(P, DOOR), key=None)
    assert blockers == ["no_threshold"]


@pytest.mark.asyncio
async def test_no_prompt_above_the_open_threshold_when_the_open_is_blocked():
    r = await make()
    tv = graduate(r)
    r.prod.set(P, DOOR, 0.95, tv=tv)  # inside boot blackout: open blocked
    assert await consider(r) is None
    assert not [p for p in r.nm.pages if p["hazard_type"] == "garage_arrival_prompt"]


@pytest.mark.asyncio
async def test_controller_tick_runs_the_auto_open_tick():
    r = await make()
    r.w.now = T0 + timedelta(days=7, seconds=1)
    await r.ctrl.async_tick()
    await settle()
    assert any(p["title"] == "Garage auto-open not ready" for p in r.nm.pages)


@pytest.mark.asyncio
async def test_d3_tripwire_counts_real_door_and_person_events():
    """Wire-in: manual opens + allowlisted home edges come from the
    controller's own state listeners."""
    r = await make()
    for _ in range(3):
        r.w.set_state(P, "not_home")
        await r.w.advance(3600)
        r.w.set_state(DOOR, "opening")
        r.w.set_state(DOOR, "open")
        await r.w.advance(5)
        r.w.set_state(P, "home")
        await r.w.advance(5)
        r.w.set_state(DOOR, "closing")
        r.w.set_state(DOOR, "closed")
    r.ao.tick(r.w.now)
    await settle()
    assert any(p["title"] == "Arrival confidence is silent" for p in r.nm.pages)


# ------------------------------------------------- Tier-3 review fix-up


@pytest.mark.asyncio
async def test_no_confirm_entity_means_no_no_entry_close_and_no_false_label():
    """A-H1: without a confirm entity "no entry" is unknowable; the person
    who walked in and left the door open is never a FALSE + page."""
    r = await make(_opts(garage_confirm_entities=[]))
    await ready(r)
    assert await consider(r) == "sent"
    r.w.set_state(DOOR, "open")
    await r.w.advance(1000)
    assert closes(r.w) == []
    assert r.cal.latest_episode("garage_open", P, DOOR)["label"] is None
    assert not [p for p in r.nm.pages if p["hazard_type"] == "garage_false_open"]


@pytest.mark.asyncio
async def test_driver_closing_behind_them_after_entry_is_not_a_reversal():
    """A-H2: occupancy after the open = entry; the manual close is not a
    reversal and the later confirm still labels HIT."""
    r = await make()
    await ready(r)
    assert await consider(r) == "sent"
    r.w.set_state(DOOR, "open")
    await r.w.advance(20)
    r.w.set_state(PRES, "on")
    await r.w.advance(40)
    r.w.set_state(DOOR, "closing")
    r.w.set_state(DOOR, "closed")
    assert r.cal.latest_episode("garage_open", P, DOOR)["label"] is None
    await r.w.advance(30)
    r.w.set_state(CONFIRM, "on")
    assert r.cal.latest_episode("garage_open", P, DOOR)["label"] == "hit"


@pytest.mark.asyncio
async def test_manual_close_with_no_entry_evidence_is_still_a_reversal():
    r = await make()
    await ready(r)
    assert await consider(r) == "sent"
    r.w.set_state(DOOR, "open")
    await r.w.advance(60)
    r.w.set_state(DOOR, "closing")
    r.w.set_state(DOOR, "closed")
    assert r.cal.latest_episode("garage_open", P, DOOR)["label"] == "false"


@pytest.mark.asyncio
async def test_prompt_yes_without_evidence_is_blocked():
    """C-1: the prompt_yes gate in open_blockers refuses a Yes when the
    evidence is gone by the time of the tap."""
    r = await make()
    await ready(r, score=0.5)
    assert await consider(r) == "prompted"
    r.prod.set(P, DOOR, 0.5, signals={"phone_gps": "far", "in_car": "off",
                                       "house_ble": "away", "exterior_vehicle": "off"})
    out = await r.ao.async_handle_action(f"URA_GARAGE_ARRIVE|yes|{P}|{DOOR}")
    assert out == "blocked"
    assert "no_evidence" in r.ctrl.last_decision["blockers"]
    assert opens(r.w) == []


@pytest.mark.asyncio
async def test_auto_open_holdoff_refuses_every_close_but_no_entry():
    """C-2: sweep / empty-garage / departure closes go through the helper and
    are refused 'holdoff'; only the no_entry close passes."""
    r = await make(_opts(auto_open_no_entry_s=0))
    await ready(r)
    assert await consider(r) == "sent"
    r.w.set_state(DOOR, "open")
    await r.w.advance(200)
    for reason, kw in (("sweep", {}), ("empty_garage", {}), ("departure", {"departure": True})):
        assert await r.ctrl.request_close(DOOR, reason, **kw) == "blocked", reason
        assert r.ctrl.last_decision["blockers"] == ["holdoff"], reason
    assert closes(r.w) == []
    assert await r.ctrl.request_close(DOOR, "no_entry", no_entry=True) == "sent"
    assert closes(r.w) == [DOOR]


@pytest.mark.asyncio
async def test_consider_ignores_a_person_not_on_the_allowlist():
    """C-3: async_consider's own allowlist check (no decision at all)."""
    r = await make()
    await ready(r)
    r.prod.set("person.ada", DOOR, 0.99, tv=r.cal.result("garage_open").table_version)
    assert await r.ao.async_consider("person.ada", DOOR) is None
    assert r.ctrl.last_decision == {}
    assert opens(r.w) == []


@pytest.mark.asyncio
async def test_open_and_close_calls_carry_the_ura_context():
    """C-4: the one cover call carries ura_write_context()."""
    uc = load("ura_context")
    r = await make()
    seen = []
    orig = r.w.hass.services.async_call

    async def _spy(domain, service, data, blocking=False, **kw):
        seen.append((service, kw.get("context")))
        return await orig(domain, service, data, blocking, **kw)

    r.w.hass.services.async_call = _spy
    await ready(r)
    assert await consider(r) == "sent"
    assert [s for s, _c in seen] == ["open_cover"]
    assert all(uc.is_ura_context(c) for _s, c in seen)


@pytest.mark.asyncio
async def test_closing_delay_ignores_a_number_with_another_name():
    """C-6: only the integration-declared Closing Delay name counts."""
    vol = "number.ratgdo_garage_b_volume"
    r = await make(door_entities_extra=[SimpleNamespace(
        entity_id=vol, domain="number", original_name="Volume")])
    r.w.seed(vol, "50", {}, LONG_AGO)
    assert r.ctrl.closing_delay_s(DOOR) == 0.0


@pytest.mark.asyncio
async def test_lockdown_close_refused_in_readback_retries_once():
    """B-M2: a lockdown close refused for readback_window gets ONE retry
    after the read-back window, through the helper."""
    r = await make()
    r.w.set_state(DOOR, "open")
    assert await r.ctrl.request_close(DOOR, "lockdown", alert=True) == "sent"
    r.w.set_state(DOOR, "open")  # reversed (obstruction)
    await r.w.advance(5)
    assert await r.ctrl.request_close(DOOR, "lockdown", alert=True) == "readback_window"
    assert closes(r.w) == [DOOR]
    await r.w.advance(29)
    assert closes(r.w) == [DOOR]
    await r.w.advance(1)
    await settle()
    assert closes(r.w) == [DOOR, DOOR]
    assert r.ctrl.last_decision["reason"] == "lockdown"


@pytest.mark.asyncio
async def test_lockdown_retry_is_single_and_cancelled_by_teardown():
    r = await make()
    r.w.set_state(DOOR, "open")
    await r.ctrl.request_close(DOOR, "lockdown", alert=True)
    r.w.set_state(DOOR, "open")
    assert await r.ctrl.request_close(DOOR, "lockdown", alert=True) == "readback_window"
    await r.ctrl.async_teardown()
    await r.w.advance(120)
    await settle()
    assert closes(r.w) == [DOOR]
    assert r.ctrl._lockdown_retry_unsubs == {}


@pytest.mark.asyncio
async def test_failed_open_call_is_dropped_from_the_ledger():
    """D-L1: a raised service call leaves no URA note, so a human open in
    the next 30 s is the human's."""
    r = await make()

    async def _boom(*a, **k):
        raise RuntimeError("esphome down")

    r.w.hass.services.async_call = _boom
    await ready(r)
    assert await consider(r) == "call_failed"
    assert r.ctrl.ledger == type(r.ctrl.ledger)(maxlen=r.ctrl.ledger.maxlen)
    assert r.cal.attribute("garage_open", DOOR, "closed", "opening", r.w.now) == "manual"


@pytest.mark.asyncio
async def test_tap_without_a_sent_prompt_does_nothing():
    """D-L3: a Yes (or No) for a prompt URA never sent is ignored."""
    r = await make()
    await ready(r, score=0.5)
    out = await r.ao.async_handle_action(f"URA_GARAGE_ARRIVE|yes|{P}|{DOOR}")
    assert out == "no_prompt"
    assert opens(r.w) == []


@pytest.mark.asyncio
async def test_prompt_answer_labels_only_the_prompted_episode():
    """A-L3: a late No labels the prompted episode, not a newer one."""
    r = await make()
    await ready(r, score=0.5)
    r.cal.evaluate("garage_open", P, DOOR, r.w.now, IN, table_version=1, episode_hint="ep1")
    assert await consider(r) == "prompted"
    await r.w.advance(400)  # > 180 s episode gap
    r.cal.evaluate("garage_open", P, DOOR, r.w.now, IN, table_version=1, episode_hint="ep2")
    assert await r.ao.async_handle_action(f"URA_GARAGE_ARRIVE|no|{P}|{DOOR}") == "labelled_no"
    eps = {e["hint"]: e for e in r.cal._decisions["garage_open"].episodes}
    assert eps["ep1"]["label"] == "false"
    assert eps["ep2"]["label"] is None


@pytest.mark.asyncio
async def test_im_arriving_double_tap_is_one_miss():
    """A-L2."""
    r = await make()
    r.prod.set(P, DOOR, 0.1, signals={**IN, "in_car": "off", "house_ble": "away"})
    await r.ao.async_im_arriving(P)
    await r.w.advance(10)
    await r.ao.async_im_arriving(P)
    assert r.cal.result("garage_open").misses == 1


@pytest.mark.asyncio
async def test_im_arriving_when_ble_home_records_no_miss():
    """D-L2: already home by BLE = not a missed arrival."""
    r = await make()
    r.prod.set(P, DOOR, 0.1, signals={**IN, "in_car": "off", "house_ble": "home"})
    assert await r.ao.async_im_arriving(P) == "sent"
    assert r.cal.result("garage_open").misses == 0


@pytest.mark.asyncio
async def test_delayed_ura_close_is_attributed_to_ura():
    """A-M1: a URA close may take 30 s + the opener's Closing Delay."""
    r = await make(delay=10)
    t = r.w.now
    r.ctrl.note_ura_command(DOOR, "close_cover", t, "sweep")
    assert r.cal.attribute("garage_open", DOOR, "open", "closing",
                           t + timedelta(seconds=40)) == "ura"
    assert r.cal.attribute("garage_open", DOOR, "open", "closing",
                           t + timedelta(seconds=41)) == "manual"


@pytest.mark.asyncio
async def test_lockdown_retry_refused_again_is_not_retried():
    """B-M2: exactly ONE retry; a refused retry schedules nothing more."""
    r = await make()
    r.w.set_state(DOOR, "open")
    await r.ctrl.request_close(DOOR, "lockdown", alert=True)
    r.w.set_state(DOOR, "open")
    assert await r.ctrl.request_close(DOOR, "lockdown", alert=True) == "readback_window"
    r.w.set_state(DOOR, "closing")  # in travel when the retry fires
    await r.w.advance(30)
    await settle()
    assert r.ctrl.last_decision["outcome"] == "in_flight"
    assert r.ctrl._lockdown_retry_unsubs == {}
    r.w.set_state(DOOR, "open")
    await r.w.advance(120)
    await settle()
    assert closes(r.w) == [DOOR]
