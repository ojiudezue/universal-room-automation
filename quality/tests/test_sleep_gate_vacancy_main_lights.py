"""SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1 (PLANNING_sleep_gate_vacancy_main_lights.md).

D1 gated vacancy turns main lights off; D2 quick-return restore; D3 exit verify
counts the exit set and retries lights only; D4 counters + page; D5 bypass
counted once per event.

Every test drives production code: ``RoomAutomation.handle_occupancy_change``,
the coordinator's ``_dispatch_occupancy_automation`` (vacancy edge + v3.16
source re-trigger), ``_delayed_exit_verify`` and ``_calculate_device_counts``.
Expected values are written by hand from the plan, not recomputed.

Harness REUSED from ``test_lighting_slice_c_manual_hold`` (real HA + URA
modules imported in a scoped fixture, restored afterwards). States here carry
``last_changed`` and ``context`` like HA's ``State``.
"""
from __future__ import annotations

import importlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from test_lighting_slice_c_manual_hold import (  # noqa: F401
    M,
    _real_modules,
    _run,
    make_room,
)


@pytest.fixture(scope="module", autouse=True)
def _bootstrap_modules(_real_modules):  # noqa: F811
    yield


def _c():
    return M["const"]


T0 = datetime(2026, 12, 17, 4, 0, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.wall = T0
        self.mono = 10_000.0

    def advance(self, seconds):
        self.wall = self.wall + timedelta(seconds=seconds)
        self.mono += seconds


@pytest.fixture
def clk(monkeypatch):
    clock = Clock()
    dt_util = M["automation"].dt_util
    monkeypatch.setattr(dt_util, "utcnow", lambda: clock.wall)
    return clock


def _person_ctx():
    return M["Context"](user_id="u1")


def _install(room, clk, stuck=()):
    """Richer states (last_changed + context) and an optional set of entities
    whose service writes do not land (a dead / refusing light)."""
    hass = room.hass
    hass.stuck = set(stuck)

    def set_state(entity_id, state, context=None):
        old = hass._states.get(entity_id)
        lc = old.last_changed if (old is not None and old.state == state) else clk.wall
        new = SimpleNamespace(entity_id=entity_id, state=state, attributes={},
                              context=context, last_changed=lc)
        hass._states[entity_id] = new
        ev = SimpleNamespace(
            data={"entity_id": entity_id, "old_state": old, "new_state": new},
            context=context,
        )
        for cb in list(hass.listeners):
            cb(ev)

    hass.set_state = set_state
    calls = hass.services.calls

    async def async_call(domain, service, data=None, blocking=False, **kw):
        data = dict(data or {})
        calls.append(SimpleNamespace(domain=domain, service=service, data=data,
                                     context=kw.get("context")))
        eids = data.get("entity_id")
        eids = [eids] if isinstance(eids, str) else list(eids or [])
        if service in ("turn_on", "turn_off"):
            for e in eids:
                if e in hass.stuck:
                    continue
                set_state(e, "on" if service == "turn_on" else "off",
                          context=kw.get("context"))

    hass.services.async_call = async_call


MAINS = ["light.main", "switch.main_sw"]


def _room(clk, sleep=True, stuck=(), **cfg):
    const = _c()
    base = {
        const.CONF_LIGHTS: list(MAINS),
        const.CONF_NIGHT_LIGHTS: ["light.night"],
        const.CONF_SLEEP_PROTECTION_ENABLED: True,
        const.CONF_SLEEP_BYPASS_MOTION: 3,
        const.CONF_EXIT_LIGHT_ACTION: const.LIGHT_ACTION_TURN_OFF,
        const.CONF_LIGHT_TRANSITION_OFF: 3,
    }
    base.update(cfg)
    room = make_room(config=base, occupied=True, sleep=sleep)
    _install(room, clk, stuck)
    room.auto._sg_monotonic = lambda: clk.mono
    # make_room builds via __new__; mirror RoomAutomation.__init__'s fields.
    room.auto._sg_restore = None
    room.auto._sg_counter_date = None
    room.auto._sg_main_off_today = 0
    room.auto._sg_restores_today = 0
    room.auto._exit_still_on_today = 0
    for e in base[const.CONF_LIGHTS] + base[const.CONF_NIGHT_LIGHTS]:
        room.hass.set_state(e, "on")
    return room


def _ids(calls, domain=None, service=None):
    out = []
    for c in calls:
        if domain is not None and c.domain != domain:
            continue
        if service is not None and c.service != service:
            continue
        e = c.data.get("entity_id")
        out.extend([e] if isinstance(e, str) else list(e or []))
    return out


def _on(room):
    return _ids(room.hass.services.calls, service="turn_on")


def _off(room):
    return _ids(room.hass.services.calls, service="turn_off")


def _vacate(room):
    const = _c()
    room.coord.data[const.STATE_OCCUPIED] = False
    _run(room.auto.handle_occupancy_change(False, {const.STATE_MOTION_DETECTED: False}))


def _enter(room, edge=True):
    const = _c()
    room.coord.data[const.STATE_OCCUPIED] = True
    room.hass.services.calls.clear()
    _run(room.auto.handle_occupancy_change(
        True, {const.STATE_MOTION_DETECTED: False}, edge=edge,
    ))


# ===========================================================================
# D1 — gated vacancy runs the main-light exit path
# ===========================================================================


def test_sleep_gate_vacancy_turns_off_main_lights(clk):
    room = _room(clk)
    _vacate(room)
    off = _off(room)
    assert set(off) == {"light.main", "switch.main_sw", "light.night"}
    assert room.hass.states.get("light.main").state == "off"
    assert room.hass.states.get("switch.main_sw").state == "off"


def test_sleep_gate_vacancy_no_night_lights_room(clk):
    const = _c()
    room = _room(clk, **{const.CONF_NIGHT_LIGHTS: []})
    _vacate(room)
    assert set(_off(room)) == {"light.main", "switch.main_sw"}


def test_sleep_gate_vacancy_respects_leave_on_when_empty(clk):
    const = _c()
    room = _room(clk, **{const.CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY: ["switch.main_sw"]})
    _vacate(room)
    off = _off(room)
    assert "switch.main_sw" not in off
    assert "light.main" in off


def test_sleep_gate_vacancy_leave_on_action_night_only(clk):
    const = _c()
    room = _room(clk, **{const.CONF_EXIT_LIGHT_ACTION: const.LIGHT_ACTION_LEAVE_ON})
    _vacate(room)
    assert _off(room) == ["light.night"]
    assert room.auto._sg_restore is None


def test_sleep_gate_vacancy_no_covers_fans_switches(clk):
    const = _c()
    room = _room(clk, **{
        const.CONF_AUTO_SWITCHES: ["switch.auto_x"],
        const.CONF_MANUAL_SWITCHES: ["switch.manual_y"],
        const.CONF_COVERS: ["cover.blind"],
        const.CONF_FANS: ["fan.ceiling"],
    })
    room.coord._is_cover_automation_enabled = lambda: True
    for e in ("switch.auto_x", "switch.manual_y", "fan.ceiling"):
        room.hass.set_state(e, "on")
    _vacate(room)
    calls = room.hass.services.calls
    assert {c.domain for c in calls} <= {"light", "switch"}
    assert set(_ids(calls, domain="switch")) == {"switch.main_sw"}


def test_sleep_gate_vacancy_kill_switch_byte_identical(clk, monkeypatch):
    monkeypatch.setattr(M["automation"], "SLEEP_GATE_MAIN_LIGHTS_OFF_ENABLED", False)
    room = _room(clk)
    room.auto._sleep_motion_count = 2
    _vacate(room)
    got = [(c.domain, c.service, c.data) for c in room.hass.services.calls]
    assert got == [("light", "turn_off",
                    {"entity_id": ["light.night"], "transition": 3})]
    assert room.auto._sg_restore is None
    assert room.auto._sleep_motion_count == 0


def test_sleep_gate_vacancy_resets_bypass_when_main_off_enabled(clk):
    const = _c()
    room = _room(clk, **{const.CONF_NIGHT_LIGHTS: []})
    room.auto._sleep_motion_count = 2
    _vacate(room)
    assert room.auto._sleep_motion_count == 0


# ===========================================================================
# D2 — quick-return restore
# ===========================================================================


def test_quick_return_restores_only_ura_turned_off_mains(clk):
    room = _room(clk)
    _vacate(room)
    clk.advance(300)
    _enter(room)
    on = _on(room)
    assert set(on) == {"light.main", "switch.main_sw", "light.night"}
    assert room.hass.states.get("light.main").state == "on"
    assert room.hass.states.get("switch.main_sw").state == "on"
    assert room.auto._sg_restore is None


def test_quick_return_window_expired(clk):
    room = _room(clk)
    _vacate(room)
    clk.advance(601)
    _enter(room)
    assert "light.main" not in _on(room)
    assert "switch.main_sw" not in _on(room)


def test_quick_return_window_boundary_inclusive(clk):
    room = _room(clk)
    _vacate(room)
    clk.advance(600)
    _enter(room)
    assert "light.main" in _on(room)


def test_quick_return_skips_already_off_light(clk):
    room = _room(clk)
    # Off before the vacancy (URA's write, so no person OFF cooldown is
    # involved): never recorded, never restored.
    room.hass.set_state("switch.main_sw", "off",
                        context=M["ura_context"].ura_write_context())
    _vacate(room)
    clk.advance(60)
    _enter(room)
    on = _on(room)
    assert "light.main" in on
    assert "switch.main_sw" not in on


def test_quick_return_skips_manual_cycle(clk):
    room = _room(clk)
    _vacate(room)
    clk.advance(120)
    room.hass.set_state("light.main", "on", context=_person_ctx())
    room.hass.set_state("light.main", "off", context=_person_ctx())
    clk.advance(60)
    _enter(room)
    on = _on(room)
    assert "light.main" not in on
    assert "switch.main_sw" in on


def test_quick_return_last_changed_bound_literal(clk):
    """bound = t + transition (3) + slack (30) = t + 33 s."""
    for late, restored in ((33, True), (34, False)):
        room = _room(clk)
        _vacate(room)
        t_off = clk.wall
        # A late off report from a cloud light, with its own (non-URA) context.
        room.hass._states["light.main"].state = "on"
        room.hass._states["light.main"].last_changed = t_off
        clk.wall = t_off + timedelta(seconds=late)
        room.hass.set_state("light.main", "off", context=_person_ctx())
        clk.advance(10)
        _enter(room)
        assert ("light.main" in _on(room)) is restored, late


def test_quick_return_survives_attribute_only_update(clk):
    room = _room(clk)
    _vacate(room)
    clk.advance(200)
    room.hass.set_state("light.main", "off", context=_person_ctx())
    clk.advance(10)
    _enter(room)
    assert "light.main" in _on(room)


def test_quick_return_once_per_vacancy(clk):
    room = _room(clk)
    _vacate(room)
    clk.advance(60)
    _enter(room)
    assert "light.main" in _on(room)
    room.hass.set_state("light.main", "off", context=M["ura_context"].ura_write_context())
    clk.advance(30)
    _enter(room)
    assert "light.main" not in _on(room)


def test_quick_return_window_zero_disabled(clk, monkeypatch):
    monkeypatch.setattr(M["automation"], "SLEEP_GATE_QUICK_RETURN_WINDOW_S", 0)
    room = _room(clk)
    _vacate(room)
    # same instant: only the window==0 guard can stop the restore
    _enter(room)
    on = _on(room)
    assert "light.main" not in on and "switch.main_sw" not in on


def test_quick_return_cleared_by_nongated_exit(clk):
    room = _room(clk)
    _vacate(room)
    assert room.auto._sg_restore is not None
    # Bypass reached: the next event runs the normal (non-gated) path.
    room.auto._sleep_motion_count = 3
    _run(room.auto.handle_occupancy_change(False, {}))
    assert room.auto._sg_restore is None


def test_quick_return_respects_off_cooldown_hold(clk):
    room = _room(clk)
    _vacate(room)
    room.auto.note_manual_light("light.main", "off")
    clk.advance(60)
    _enter(room)
    on = _on(room)
    assert "light.main" not in on
    assert "switch.main_sw" in on


# --- coordinator paths -------------------------------------------------------


class CoordSelf:
    """Real coordinator methods bound to a room built by ``_room``."""

    def __init__(self, room):
        C = M["coordinator"].UniversalRoomCoordinator
        self._C = C
        self.hass = room.hass
        self.automation = room.auto
        self.data = room.coord.data
        self.switches = {"automation": True, "manual_mode": False}
        self.entry = SimpleNamespace(entry_id="room_1_entry",
                                     async_create_background_task=self._bg)
        self.tasks = []
        self._last_occupied_state = True
        self._last_occupancy_source = "ble"
        self._last_source_reentry_time = None
        self._last_exit_verify_time = None
        self._last_exit_verify_result = None

    def _bg(self, hass, coro, name=None):
        self.tasks.append((name, coro))

    def __getattr__(self, name):
        fn = getattr(self._C, name)
        return fn.__get__(self)

    def _get_room_switch_state(self, suffix):
        return self.switches.get(suffix)

    def _get_config(self, key, default=None):
        return self.automation.config.get(key, default)


def _dispatch(cs, occupied, source="motion", was_occupied=None, now=None):
    const = _c()
    data = {const.STATE_OCCUPIED: occupied, const.STATE_OCCUPANCY_SOURCE: source,
            const.STATE_MOTION_DETECTED: False}
    cs.data[const.STATE_OCCUPIED] = occupied
    if was_occupied is None:
        was_occupied = cs._last_occupied_state
    _run(cs._dispatch_occupancy_automation(
        data, was_occupied, "Den", now or datetime(2026, 12, 17, 4, 0, tzinfo=timezone.utc),
    ))
    for _name, coro in cs.tasks:
        coro.close()
    names = [n for n, _ in cs.tasks]
    cs.tasks.clear()
    return names


def test_quick_return_not_on_source_retrigger(clk):
    room = _room(clk)
    cs = CoordSelf(room)
    # real vacancy edge through the coordinator
    names = _dispatch(cs, False, source="none")
    assert any(n and n.startswith("ura_delayed_exit_verify_") for n in names)
    record = room.auto._sg_restore
    assert record is not None
    clk.advance(60)
    # v3.16 re-trigger (room already occupied, ble -> motion): not an edge
    cs._last_occupied_state = True
    cs._last_occupancy_source = "ble"
    room.hass.services.calls.clear()
    _dispatch(cs, True, source="motion")
    assert "light.main" not in _on(room)
    assert room.auto._sg_restore is record
    # the following real edge restores
    cs._last_occupied_state = False
    room.hass.services.calls.clear()
    _dispatch(cs, True, source="motion")
    assert "light.main" in _on(room)


async def _nosleep(_s):
    return None


def _verify(cs, monkeypatch, hook=None):
    delays = []

    async def fake_sleep(s):
        delays.append(s)
        if hook is not None:
            hook(len(delays))

    monkeypatch.setattr(M["coordinator"].asyncio, "sleep", fake_sleep)
    _run(cs._delayed_exit_verify("Den", {}))
    return delays


def test_exit_verify_retry_preserves_quick_return_record(clk, monkeypatch):
    room = _room(clk, stuck={"light.main"})
    _vacate(room)
    record = room.auto._sg_restore
    assert record is not None and "light.main" in record[0]
    count_before = room.auto._sleep_motion_count
    cs = CoordSelf(room)
    room.hass.services.calls.clear()
    _verify(cs, monkeypatch)
    assert "light.main" in _off(room)          # the retry ran
    assert room.auto._sg_restore is record      # record untouched
    assert room.auto._sleep_motion_count == count_before
    room.hass.stuck.clear()


def test_quick_return_late_verify_retry_off_fails_safe(clk, monkeypatch):
    """The verify retry turned the light off later than the last_changed
    bound. Even with URA's context it is not restored (Review A M1: the bound
    is mandatory, fail safe)."""
    room = _room(clk, stuck={"light.main"})
    _vacate(room)
    cs = CoordSelf(room)

    def unstick(n):
        if n == 1:
            clk.advance(60)
            room.hass.stuck.clear()

    _verify(cs, monkeypatch, hook=unstick)
    assert room.hass.states.get("light.main").state == "off"
    clk.advance(60)
    _enter(room)
    on = _on(room)
    assert "light.main" not in on
    assert "switch.main_sw" in on


def test_quick_return_skips_room_lights_switch_toggle(clk):
    """A person toggles URA's own Room lights switch on -> off inside the
    window: the state carries URA's context but last_changed is past the
    bound, so the light is not turned back on."""
    room = _room(clk)
    _vacate(room)
    clk.advance(120)
    ura = M["ura_context"].ura_write_context
    room.hass.set_state("light.main", "on", context=ura())
    room.hass.set_state("light.main", "off", context=ura())
    clk.advance(30)
    _enter(room)
    on = _on(room)
    assert "light.main" not in on
    assert "switch.main_sw" in on


def test_exit_verify_superseded_by_new_vacancy_edge(clk, monkeypatch, pages):
    """vacant -> occupied -> vacant inside the wait: only the newest verify
    retries and counts (Review B M1)."""
    room = _room(clk, sleep=False, stuck={"light.main"})
    cs = CoordSelf(room)
    cs._last_occupied_state = True
    tasks = []
    cs._bg = lambda hass, coro, name=None: tasks.append(coro)
    cs.entry.async_create_background_task = cs._bg
    const = _c()

    def edge(occ):
        data = {const.STATE_OCCUPIED: occ, const.STATE_OCCUPANCY_SOURCE: "motion",
                const.STATE_MOTION_DETECTED: False}
        cs.data[const.STATE_OCCUPIED] = occ
        _run(cs._dispatch_occupancy_automation(data, not occ, "Den", T0))

    edge(False)
    edge(True)
    edge(False)
    assert len(tasks) == 2
    monkeypatch.setattr(M["coordinator"].asyncio, "sleep", _nosleep)
    room.hass.services.calls.clear()
    for coro in tasks:
        _run(coro)
    retries = [c for c in room.hass.services.calls
               if c.service == "turn_off" and "light.main" in _ids([c])]
    assert len(retries) == 1
    assert room.auto._exit_still_on_today == 1
    assert pages == []


def test_exit_verify_counts_exit_set_not_area(clk, monkeypatch):
    room = _room(clk, sleep=False)
    room.hass.set_state("light.other_room", "on")
    _vacate(room)
    cs = CoordSelf(room)
    room.hass.services.calls.clear()
    _verify(cs, monkeypatch)
    assert cs._last_exit_verify_result == "confirmed"
    assert room.hass.services.calls == []
    # an exit-set light still on -> one retry
    room2 = _room(clk, sleep=False, stuck={"light.main"})
    _vacate(room2)
    cs2 = CoordSelf(room2)
    room2.hass.stuck.clear()
    room2.hass.services.calls.clear()
    _verify(cs2, monkeypatch)
    assert cs2._last_exit_verify_result == "retried"
    assert "light.main" in _off(room2)


def test_exit_verify_ignores_leave_on_and_area_switches(clk, monkeypatch):
    const = _c()
    room = _room(clk, sleep=False,
                 **{const.CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY: ["switch.main_sw"]})
    _vacate(room)
    room.hass.set_state("switch.always_on_plug", "on")
    room.hass.set_state("switch.ura_room_automation", "on")
    assert room.hass.states.get("switch.main_sw").state == "on"
    cs = CoordSelf(room)
    room.hass.services.calls.clear()
    _verify(cs, monkeypatch)
    assert cs._last_exit_verify_result == "confirmed"
    assert room.hass.services.calls == []


def test_exit_verify_delay_includes_transition(clk, monkeypatch):
    const = _c()
    room = _room(clk, sleep=False, **{const.CONF_LIGHT_TRANSITION_OFF: 5})
    _vacate(room)
    cs = CoordSelf(room)
    assert _verify(cs, monkeypatch) == [8]


def test_exit_verify_retry_lights_only(clk, monkeypatch):
    const = _c()
    room = _room(clk, sleep=False, stuck={"light.main"}, **{
        const.CONF_AUTO_SWITCHES: ["switch.auto_x"],
        const.CONF_MANUAL_SWITCHES: ["switch.manual_y"],
        const.CONF_COVERS: ["cover.blind"],
    })
    room.coord._is_cover_automation_enabled = lambda: True
    _vacate(room)
    for e in ("switch.auto_x", "switch.manual_y"):
        room.hass.set_state(e, "on")
    released = []
    room.auto.release_light_holds_on_vacancy = lambda: released.append(1)
    room.auto._sleep_motion_count = 2
    cs = CoordSelf(room)
    room.hass.services.calls.clear()
    _verify(cs, monkeypatch)
    calls = room.hass.services.calls
    assert calls, "a retry must have run"
    assert {c.domain for c in calls} <= {"light", "switch"}
    assert "switch.auto_x" not in _ids(calls) and "switch.manual_y" not in _ids(calls)
    assert released == []
    assert room.auto._sleep_motion_count == 2


def test_exit_verify_retry_under_sleep_gate(clk, monkeypatch):
    # D1 switch on: gated retry turns the mains off.
    room = _room(clk, stuck={"light.main"})
    _vacate(room)
    cs = CoordSelf(room)
    room.hass.services.calls.clear()
    _verify(cs, monkeypatch)
    assert "light.main" in _off(room)
    assert room.auto._sleep_motion_count == 0
    # D1 switch off: mains are left on on purpose; the verify does not count
    # them and does not retry.
    monkeypatch.setattr(M["automation"], "SLEEP_GATE_MAIN_LIGHTS_OFF_ENABLED", False)
    room2 = _room(clk)
    _vacate(room2)
    assert room2.hass.states.get("light.main").state == "on"
    cs2 = CoordSelf(room2)
    room2.hass.services.calls.clear()
    _verify(cs2, monkeypatch)
    assert cs2._last_exit_verify_result == "confirmed"
    assert room2.hass.services.calls == []


# --- device counts (registry precedence) ------------------------------------


def _fake_registries(monkeypatch, entities, devices):
    er = M["coordinator"].er
    dr = importlib.import_module("homeassistant.helpers.device_registry")
    ereg, dreg = object(), object()
    monkeypatch.setattr(er, "async_get", lambda _h: ereg)
    monkeypatch.setattr(dr, "async_get", lambda _h: dreg)
    monkeypatch.setattr(er, "async_entries_for_area",
                        lambda _r, a: [e for e in entities if e.area_id == a])
    monkeypatch.setattr(dr, "async_entries_for_area",
                        lambda _r, a: [d for d in devices if d.area_id == a])
    monkeypatch.setattr(er, "async_entries_for_device",
                        lambda _r, did, *a: [e for e in entities if e.device_id == did])


def _ent(eid, area=None, device=None, platform="hue"):
    return SimpleNamespace(entity_id=eid, area_id=area, device_id=device,
                           platform=platform, domain=eid.split(".")[0])


def test_device_counts_device_area_fallback(clk, monkeypatch):
    room = _room(clk, sleep=False)
    entities = [
        _ent("light.dev_only", device="d1"),                  # area via device
        _ent("light.ent_area", area="bath"),                  # entity area
        _ent("light.elsewhere", area="bedroom", device="d1"),  # own area wins
        _ent("switch.dev_sw", device="d1", platform="shelly"),
    ]
    devices = [SimpleNamespace(id="d1", area_id="bath")]
    _fake_registries(monkeypatch, entities, devices)
    for e in ("light.dev_only", "light.ent_area", "light.elsewhere", "switch.dev_sw"):
        room.hass.set_state(e, "on")
    cs = CoordSelf(room)
    counts = cs._calculate_device_counts("bath")
    assert counts["lights_on"] == 2
    assert counts["switches_on"] == 1


def test_device_counts_skips_ura_platform(clk, monkeypatch):
    room = _room(clk, sleep=False)
    entities = [
        _ent("switch.ura_auto", area="bath", platform="universal_room_automation"),
        _ent("switch.plug", area="bath", platform="shelly"),
    ]
    _fake_registries(monkeypatch, entities, [])
    room.hass.set_state("switch.ura_auto", "on")
    room.hass.set_state("switch.plug", "on")
    cs = CoordSelf(room)
    assert cs._calculate_device_counts("bath")["switches_on"] == 1


# ===========================================================================
# D4 — counters and the trip-wire
# ===========================================================================


@pytest.fixture
def pages(monkeypatch):
    fired = []
    nm = importlib.import_module(
        "custom_components.universal_room_automation.domain_coordinators._stuck_signal_nm"
    )

    async def fake_fire(hass, kind, key, diagnosis, remedy="", **kw):
        fired.append((kind, tuple(key), kw.get("severity")))
        return True

    monkeypatch.setattr(nm, "fire_stuck_signal", fake_fire)
    return fired


def _still_on_vacancy(room, cs, monkeypatch, hook=None):
    _vacate(room)
    room.coord.data[_c().STATE_OCCUPIED] = False
    _verify(cs, monkeypatch, hook)
    room.coord.data[_c().STATE_OCCUPIED] = True


def test_still_on_after_retry_pages_on_second_in_day(clk, monkeypatch, pages):
    room = _room(clk, sleep=False, stuck={"light.main"})
    cs = CoordSelf(room)
    _still_on_vacancy(room, cs, monkeypatch)
    assert cs._last_exit_verify_result == "still_on_after_retry"
    assert room.auto._exit_still_on_today == 1
    assert pages == []
    _still_on_vacancy(room, cs, monkeypatch)
    assert room.auto._exit_still_on_today == 2
    assert pages == [("exit_lights_still_on", ("room_1_entry",), "HIGH")]


def test_still_on_after_retry_ignores_person_turned_on(clk, monkeypatch, pages):
    const = _c()
    room = _room(clk, sleep=False, stuck={"light.main"},
                 **{const.CONF_LIGHTS: ["light.main"]})
    room.hass.stuck = set()
    cs = CoordSelf(room)

    def person_on(n):
        if n == 1:
            clk.advance(5)
            room.hass.set_state("light.main", "on", context=_person_ctx())
            room.hass.stuck = {"light.main"}

    for _ in range(2):
        room.hass.stuck = set()
        room.hass.set_state("light.main", "on")
        _still_on_vacancy(room, cs, monkeypatch, hook=person_on)
        assert cs._last_exit_verify_result == "still_on_after_retry"
    assert room.auto._exit_still_on_today == 0
    assert pages == []


def test_counters_increment_on_gated_off_and_restore(clk):
    room = _room(clk)
    _vacate(room)
    assert room.auto._sg_main_off_today == 1
    assert room.auto._sg_restores_today == 0
    clk.advance(60)
    _enter(room)
    assert room.auto._sg_restores_today == 1


# ===========================================================================
# D5 — bypass counted once per event (F1)
# ===========================================================================


def test_bypass_counts_one_per_event(clk):
    const = _c()
    room = _room(clk)
    room.auto._sleep_motion_count = 0
    _run(room.auto.handle_occupancy_change(True, {const.STATE_MOTION_DETECTED: True}))
    assert room.auto._sleep_motion_count == 1
    _run(room.auto.handle_occupancy_change(True, {const.STATE_MOTION_DETECTED: True}))
    assert room.auto._sleep_motion_count == 2
