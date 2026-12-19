"""NIGHT-LIGHT-QUIET-HOURS-1 (PLANNING_night_light_quiet_hours.md) — D1 / D1b / D3.

INV-NLQ: with the room's quiet toggle on and start T, while quiet is active
no automatic URA path issues a ``turn_on`` that includes one of the room's
night lights. INV-NLQ-OFF: quiet never blocks a ``turn_off`` and never
suppresses a slot scene for the main lights.

Every test drives production code (``handle_occupancy_change``,
``_control_lights_entry``, ``_turn_on_night_lights``, the real
``ActuatorReconciler._reconcile_one``, ``light_hold_allowed``) and asserts on
the service calls emitted. Expected values are hand-written literals from the
plan (no imported constants for boundaries).

Harness REUSED from ``test_lighting_slice_c_manual_hold`` (real HA + URA
modules in a scoped fixture, restored afterwards).
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from test_lighting_slice_c_manual_hold import (  # noqa: F401
    M,
    _real_modules,
    _run,
    _targets,
    make_room,
)


@pytest.fixture(scope="module", autouse=True)
def _bootstrap_modules(_real_modules):  # noqa: F811
    yield


DOMAIN = "universal_room_automation"
NIGHT = "light.night"
MAIN = "light.main"
CHI = ZoneInfo("America/Chicago")


def _c():
    return M["const"]


class Clock:
    def __init__(self, when):
        self.now = when


@pytest.fixture
def clk(monkeypatch):
    clock = Clock(datetime(2026, 12, 18, 3, 20, tzinfo=CHI))
    dt_util = M["automation"].dt_util
    monkeypatch.setattr(dt_util, "now", lambda *a, **k: clock.now)
    return clock


def _room(clk, *, quiet=True, start="01:00:00", house="sleep", occupied=True,
          sleep=False, **cfg):
    const = _c()
    base = {
        const.CONF_LIGHTS: [MAIN],
        const.CONF_NIGHT_LIGHTS: [NIGHT],
    }
    if quiet is not None:
        base[const.CONF_NIGHT_LIGHT_QUIET_ENABLED] = quiet
    if start is not None:
        base[const.CONF_NIGHT_LIGHT_QUIET_START] = start
    base.update(cfg)
    room = make_room(config=base, occupied=occupied, sleep=sleep)
    room.auto._sg_counter_date = None
    room.auto._sg_main_off_today = 0
    room.auto._sg_restores_today = 0
    room.auto._exit_still_on_today = 0
    room.auto._nlq_suppressed_today = 0
    room.auto._sg_restore = None
    room.auto._sg_monotonic = lambda: 1000.0
    if house is not None:
        room.hass.data[DOMAIN]["coordinator_manager"] = SimpleNamespace(house_state=house)
    for e in (MAIN, NIGHT):
        room.hass.set_state(e, "off")
    room.hass.services.calls.clear()
    return room


def _at(clk, h, m, s=0, day=18, month=12, year=2026, tz=CHI, fold=0):
    clk.now = datetime(year, month, day, h, m, s, tzinfo=tz, fold=fold)


def _on(room):
    return _targets(room.hass, "turn_on")


def _scene_calls(room):
    return [c for c in room.hass.services.calls if c.domain == "scene"]


# ===========================================================================
# D1 — canonical sites (plan §3 rows 1-5)
# ===========================================================================


def test_nlq_sleep_gate_suppressed(clk):
    """Site 1: the per-room sleep gate (occupied) fires night lights."""
    const = _c()
    room = _room(clk, sleep=True, **{const.CONF_SLEEP_PROTECTION_ENABLED: True,
                                     const.CONF_SLEEP_BYPASS_MOTION: 3})
    _run(room.auto.handle_occupancy_change(True, {const.STATE_MOTION_DETECTED: False}))
    assert NIGHT not in _on(room)
    # Discriminator: same event at 00:30 (outside the window) lights it.
    _at(clk, 0, 30)
    room.hass.services.calls.clear()
    _run(room.auto.handle_occupancy_change(True, {const.STATE_MOTION_DETECTED: False}))
    assert NIGHT in _on(room)


def test_nlq_entry_sleep_branch_suppressed(clk):
    """Site 2: entry, sleep-lighting branch."""
    room = _room(clk, sleep=True)
    _run(room.auto._control_lights_entry({}))
    assert NIGHT not in _on(room)
    _at(clk, 0, 30)
    room.hass.services.calls.clear()
    _run(room.auto._control_lights_entry({}))
    assert NIGHT in _on(room)


def test_nlq_entry_nl_only_house_sleep_suppressed(clk):
    """Site 3: night-light-only path at dusk with the house in Sleep (the
    03:20 path for Kitchen Hallway Garage: sleep protection off)."""
    const = _c()
    room = _room(clk, **{const.CONF_LIGHTS: []})
    _run(room.auto._control_lights_entry({const.STATE_ILLUMINANCE: 0}))
    assert _on(room) == []
    _at(clk, 0, 30)
    room.hass.services.calls.clear()
    _run(room.auto._control_lights_entry({const.STATE_ILLUMINANCE: 0}))
    assert _on(room) == [NIGHT]


@pytest.mark.parametrize("picker", [True, False])
def test_nlq_picker_and_default_paths_suppressed(clk, picker):
    """Sites 4 (on-entry picker) and 5 (default path): mains still come on."""
    const = _c()
    extra = {const.CONF_LIGHTS_ON_ENTRY: [MAIN, NIGHT]} if picker else {}
    room = _room(clk, house="home_night", **extra)
    _run(room.auto._control_lights_entry({const.STATE_ILLUMINANCE: 0}))
    on = _on(room)
    assert MAIN in on and NIGHT not in on
    _at(clk, 0, 30)
    room = _room(clk, house="home_night", **extra)
    _run(room.auto._control_lights_entry({const.STATE_ILLUMINANCE: 0}))
    on = _on(room)
    assert MAIN in on and NIGHT in on


# ===========================================================================
# D1 — reconciler (site 8)
# ===========================================================================


def test_nlq_reconciler_skip_reason(clk):
    room = _room(clk, sleep=True)
    _run(room.rec._reconcile_one(NIGHT))
    assert _on(room) == []
    assert room.rec._last_skip_reason == "night_light_quiet"
    # Outside the window the reconciler asserts the night light ON.
    _at(clk, 0, 30)
    room.rec._last_skip_reason = None
    _run(room.rec._reconcile_one(NIGHT))
    assert NIGHT in _on(room)


def test_nlq_reconciler_vacancy_off_still_asserted(clk):
    """INV-NLQ-OFF: night light on, room vacant, quiet active ⇒ OFF asserted."""
    room = _room(clk, occupied=False)
    room.hass.set_state(NIGHT, "on")
    room.hass.services.calls.clear()
    assert room.auto.night_light_quiet_active() is True
    _run(room.rec._reconcile_one(NIGHT))
    assert _targets(room.hass, "turn_off") == [NIGHT]
    assert _on(room) == []


def test_nlq_manual_on_left_alone_by_light_hold_off(clk):
    """Operator default: quiet never filters an OFF list (manual ON stays
    under the vacancy rule only)."""
    room = _room(clk)
    assert room.auto.light_hold_allowed([NIGHT, MAIN], "off") == [NIGHT, MAIN]


# ===========================================================================
# D1 / D1b — scenes (sites 9, 10)
# ===========================================================================


def test_nlq_sleep_scene_falls_back(clk):
    const = _c()
    room = _room(clk, sleep=True, **{const.CONF_LIGHT_SCENE_SLEEP: "scene.sleepy"})
    room.hass.set_state("scene.sleepy", "scening")
    room.hass.services.calls.clear()
    _run(room.auto._control_lights_entry({}))
    assert _scene_calls(room) == []
    assert NIGHT not in _on(room)


def test_nlq_evening_scene_still_fires_for_mains(clk):
    """D1b: T=01:00, home_night, dark, evening scene + night light ⇒ the
    scene fires (result applied, not hold)."""
    const = _c()
    room = _room(clk, house="home_night",
                 **{const.CONF_LIGHT_SCENE_EVENING: "scene.evening"})
    room.hass.set_state("scene.evening", "scening")
    room.hass.services.calls.clear()
    results = []
    orig = room.auto._activate_scene_checked

    async def _spy(slot, scene_id, entry_set):
        r = await orig(slot, scene_id, entry_set)
        results.append(r)
        return r

    room.auto._activate_scene_checked = _spy
    _run(room.auto._control_lights_entry({const.STATE_ILLUMINANCE: 0}))
    assert [c.data["entity_id"] for c in _scene_calls(room)] == ["scene.evening"]
    assert results == ["applied"]
    assert NIGHT not in _on(room)


# ===========================================================================
# Choke-point ordering + counter
# ===========================================================================


def test_nlq_oracle_none_still_filters(clk):
    room = _room(clk)
    room.auto._light_oracle = lambda: None
    assert room.auto.light_hold_allowed([MAIN, NIGHT], "on") == [MAIN]


def test_nlq_oracle_raises_still_filters(clk):
    class Boom:
        def allowed(self, *a, **k):
            raise RuntimeError("boom")

    room = _room(clk)
    room.auto._light_oracle = lambda: Boom()
    assert room.auto.light_hold_allowed([MAIN, NIGHT], "on") == [MAIN]


def test_nlq_counter_one_per_suppressed_dispatch(clk):
    """One count per canonical event; reconciler skips are not counted."""
    room = _room(clk, sleep=True)
    _run(room.auto._control_lights_entry({}))
    assert room.auto._nlq_suppressed_today == 1
    _run(room.auto._control_lights_entry({}))
    assert room.auto._nlq_suppressed_today == 2
    # Reconciler skip: reason recorded, counter unchanged (event flag
    # cleared first so only count=False can keep it at 2).
    room.auto._nlq_event_counted = False
    _run(room.rec._reconcile_one(NIGHT))
    assert room.rec._last_skip_reason == "night_light_quiet"
    assert room.auto._nlq_suppressed_today == 2
    # A dispatch with no night light does not count.
    room.auto._nlq_event_counted = False
    room.auto.light_hold_allowed([MAIN], "on")
    assert room.auto._nlq_suppressed_today == 2
    # Local-midnight roll resets it.
    _at(clk, 3, 20, day=19)
    room.auto._sg_roll_counters()
    assert room.auto._nlq_suppressed_today == 0


def test_nlq_counter_once_when_night_light_in_main_and_night_lists(clk):
    """Night light listed in both CONF_LIGHTS and CONF_NIGHT_LIGHTS: one
    entry event filters it on two calls but counts once."""
    const = _c()
    room = _room(clk, house="home_night", **{const.CONF_LIGHTS: [MAIN, NIGHT]})
    _run(room.auto._control_lights_entry({const.STATE_ILLUMINANCE: 0}))
    assert NIGHT not in _on(room)
    assert room.auto._nlq_suppressed_today == 1
    # Two filtering dispatches inside ONE event (event flag reset once, as
    # at the top of _control_lights_entry) count once.
    room.auto._nlq_event_counted = False
    _run(room.auto._turn_on_night_lights(mode="sleep"))
    room.auto.light_hold_allowed([MAIN, NIGHT], "on")
    assert room.auto._nlq_suppressed_today == 2
    # Sleep-gate event (handle_occupancy_change) counts once too.
    room2 = _room(clk, sleep=True, **{const.CONF_SLEEP_PROTECTION_ENABLED: True,
                                       const.CONF_SLEEP_BYPASS_MOTION: 3})
    _run(room2.auto.handle_occupancy_change(True, {const.STATE_MOTION_DETECTED: False}))
    _run(room2.auto.handle_occupancy_change(True, {const.STATE_MOTION_DETECTED: False}))
    assert room2.auto._nlq_suppressed_today == 2


def test_nlq_last_action_reports_dispatched_and_quiet(clk):
    """LOW-1: the decision text names what was actually dispatched."""
    const = _c()
    actions = []
    room = _room(clk, **{const.CONF_LIGHTS: []})
    room.coord.set_last_action = lambda *a, **k: actions.append(a)
    _run(room.auto._control_lights_entry({const.STATE_ILLUMINANCE: 0}))
    assert actions[-1] == ("turn_on",
                           "Turned on 0 night light(s) (sleep); 1 held off by night-light quiet",
                           [])
    _at(clk, 0, 30)
    room = _room(clk, **{const.CONF_LIGHTS: []})
    room.coord.set_last_action = lambda *a, **k: actions.append(a)
    _run(room.auto._control_lights_entry({const.STATE_ILLUMINANCE: 0}))
    assert actions[-1] == ("turn_on", "Turned on 1 night light(s) (sleep)", [NIGHT])


def test_nlq_attributes_on_automation_health(clk):
    """D3: the Automation Health sensor (sleep_gate_restores_today's home)
    exposes night_light_quiet + night_light_quiet_suppressed_today."""
    room = _room(clk, sleep=True)
    _run(room.auto._turn_on_night_lights(mode="sleep"))
    assert room.auto.night_light_quiet_status() == "active"
    _at(clk, 0, 30)
    assert room.auto.night_light_quiet_status() == "inactive"
    off_room = _room(clk, quiet=False)
    assert off_room.auto.night_light_quiet_status() == "off"


# ===========================================================================
# Byte-identical when unset / disabled
# ===========================================================================


def _sequence(room):
    return [(c.domain, c.service, c.data) for c in room.hass.services.calls]


@pytest.mark.parametrize("path", ["sleep_gate", "entry_sleep", "nl_only", "default", "reconciler"])
def test_nlq_unset_byte_identical(clk, path):
    const = _c()

    def drive(room):
        if path == "sleep_gate":
            _run(room.auto.handle_occupancy_change(True, {const.STATE_MOTION_DETECTED: False}))
        elif path == "entry_sleep":
            _run(room.auto._control_lights_entry({}))
        elif path in ("nl_only", "default"):
            _run(room.auto._control_lights_entry({const.STATE_ILLUMINANCE: 0}))
        else:
            _run(room.rec._reconcile_one(NIGHT))
        return _sequence(room)

    sleep = path in ("sleep_gate", "entry_sleep", "reconciler")
    extra = {const.CONF_SLEEP_PROTECTION_ENABLED: True,
             const.CONF_SLEEP_BYPASS_MOTION: 3} if path == "sleep_gate" else {}
    if path == "nl_only":
        extra[const.CONF_LIGHTS] = []
    absent = drive(_room(clk, quiet=None, start=None, sleep=sleep, **extra))
    disabled = drive(_room(clk, quiet=False, start="01:00:00", sleep=sleep, **extra))
    assert absent == disabled
    assert any(NIGHT in (c[2].get("entity_id") or []) for c in absent if c[1] == "turn_on")


# ===========================================================================
# "Until the house wakes" — predicate through RoomAutomation
# ===========================================================================


def test_nlq_waking_releases(clk):
    room = _room(clk, house="waking", sleep=True)
    _at(clk, 5, 30)
    assert room.auto.night_light_quiet_active() is False
    _run(room.auto._turn_on_night_lights(mode="sleep"))
    assert NIGHT in _on(room)


def test_nlq_home_day_not_quiet(clk):
    room = _room(clk, house="home_day")
    _at(clk, 1, 5)
    assert room.auto.night_light_quiet_active() is False
    room.hass.data[DOMAIN]["coordinator_manager"].house_state = "home_night"
    assert room.auto.night_light_quiet_active() is True


@pytest.mark.parametrize("house", ["sleep", "home_night", "vacation", "guest"])
def test_nlq_non_wake_states_are_quiet(clk, house):
    room = _room(clk, house=house)
    assert room.auto.night_light_quiet_active() is True


@pytest.mark.parametrize("house", ["waking", "home_day", "away", "arriving"])
def test_nlq_wake_and_departure_states_end_quiet(clk, house):
    """Fix-up 3: waking -> home_day -> away/arriving before the cap does not
    re-arm quiet."""
    room = _room(clk, house=house)
    _at(clk, 7, 0)
    assert room.auto.night_light_quiet_active() is False
    _run(room.auto._turn_on_night_lights(mode="day"))
    assert NIGHT in _on(room)


def test_nlq_resleep_reenters_quiet(clk):
    room = _room(clk, house="waking")
    _at(clk, 5, 0)
    assert room.auto.night_light_quiet_active() is False
    room.hass.data[DOMAIN]["coordinator_manager"].house_state = "sleep"
    assert room.auto.night_light_quiet_active() is True


def test_nlq_clock_end_cap(clk):
    room = _room(clk, house="sleep")
    _at(clk, 10, 59, 59)
    assert room.auto.night_light_quiet_active() is True
    _at(clk, 11, 0, 0)
    assert room.auto.night_light_quiet_active() is False
    _at(clk, 11, 0, 1)
    assert room.auto.night_light_quiet_active() is False
    _at(clk, 0, 59, 59)
    assert room.auto.night_light_quiet_active() is False
    _at(clk, 1, 0, 0)
    assert room.auto.night_light_quiet_active() is True


def test_nlq_house_state_read_failure_is_quiet(clk):
    room = _room(clk, house=None)  # no coordinator_manager ⇒ "" read
    assert room.auto._read_current_house_state() == ""
    assert room.auto.night_light_quiet_active() is True


def test_nlq_window_wraps_midnight(clk):
    room = _room(clk, start="22:00:00", house="home_night")
    for (h, m), want in (((21, 59), False), ((22, 0), True), ((23, 59), True),
                         ((0, 0), True), ((7, 59), True), ((8, 0), False)):
        _at(clk, h, m)
        assert room.auto.night_light_quiet_active() is want, (h, m)


def test_nlq_dst_spring_forward(clk):
    """2027-03-14 America/Chicago: 02:00 CST jumps to 03:00 CDT. T=02:30 is
    in the skipped hour; wall-clock comparison still opens the window."""
    room = _room(clk, start="02:30", house="sleep")
    _at(clk, 1, 59, year=2027, month=3, day=14)
    assert room.auto.night_light_quiet_active() is False
    _at(clk, 3, 10, year=2027, month=3, day=14)
    assert room.auto.night_light_quiet_active() is True
    _at(clk, 12, 29, year=2027, month=3, day=14)
    assert room.auto.night_light_quiet_active() is True
    _at(clk, 12, 30, year=2027, month=3, day=14)
    assert room.auto.night_light_quiet_active() is False


def test_nlq_dst_fall_back(clk):
    """2026-11-01 America/Chicago: 01:00-01:59 happens twice."""
    room = _room(clk, house="sleep")
    _at(clk, 1, 30, year=2026, month=11, day=1, fold=0)  # CDT
    assert room.auto.night_light_quiet_active() is True
    _at(clk, 1, 30, year=2026, month=11, day=1, fold=1)  # CST
    assert room.auto.night_light_quiet_active() is True
    _at(clk, 10, 59, year=2026, month=11, day=1)
    assert room.auto.night_light_quiet_active() is True
    _at(clk, 11, 0, year=2026, month=11, day=1)
    assert room.auto.night_light_quiet_active() is False


def test_nlq_bad_time_fails_open(clk):
    room = _room(clk, start="25:99")
    assert room.auto.night_light_quiet_active() is False
    _run(room.auto._turn_on_night_lights(mode="sleep"))
    assert NIGHT in _on(room)


def test_nlq_max_hours_in_range():
    assert 1 <= _c().NIGHT_LIGHT_QUIET_MAX_HOURS <= 23
    assert _c().NIGHT_LIGHT_QUIET_MAX_HOURS == 10
    assert tuple(_c().NIGHT_LIGHT_QUIET_WAKE_STATES) == ("waking", "home_day", "away", "arriving")
