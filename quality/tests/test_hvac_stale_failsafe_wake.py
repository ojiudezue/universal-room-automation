"""HVAC-STALE-FAILSAFE-WAKE-AWAY-1: the stale-occupancy clock is pinned
while the house is in Sleep. Drives the real ZoneManager.update_room_conditions
(world from the golden replay harness)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

import _hvac_ev_shadow_replay as R
import _w1b_harness as H
from _hvac_ev_shadow_replay import _hvac_zones

T0 = datetime(2026, 12, 28, 22, 0, tzinfo=timezone.utc)


def _world():
    w = R.Replay()
    return w


def _pass(w, now, hs, occupied: bool, zone_ids=None):
    for r, c in w.coords.items():
        on = occupied and r == "bed1"
        c.active = on
        c.ev = now if on else c.ev
        if on and c.onset is None:
            c.onset = now
        c.data = {"occupied": on}
    with patch.object(_hvac_zones.dt_util, "now", return_value=now), \
         patch.object(_hvac_zones.dt_util, "utcnow", return_value=now):
        w.zm.update_room_conditions(house_state=hs, zone_ids=zone_ids,
                                    entry_dwell_s=300.0, return_window_s=600.0)
    return w.zm.zones["zone_1"].continuous_occupied_since


def test_wake_clock_equals_last_sleep_pass():
    w = _world()
    t = T0
    assert _pass(w, t, "home_night", True) == T0
    last = None
    for i in range(1, 100):  # 22:05 .. ~06:15, all sleep
        t = T0 + timedelta(minutes=5 * i)
        last = t
        assert _pass(w, t, "sleep", True) == t
    # waking held >= 3 passes: clock equals the last Sleep pass exactly.
    for k in range(1, 4):
        tw = last + timedelta(minutes=5 * k)
        assert _pass(w, tw, "waking", True) == last
    # 06:xx age is minutes, not 8 h (D6 limit 4 h cannot trip)
    assert (tw - last) < timedelta(hours=1)


def test_unoccupied_sleep_zone_stays_none():
    w = _world()
    for i in range(5):
        assert _pass(w, T0 + timedelta(minutes=5 * i), "sleep", False) is None


def test_non_sleep_byte_identical():
    w = _world()
    for hs in ("home_day", "home_evening", "home_night", "away", "guest", "waking"):
        w = _world()
        assert _pass(w, T0, hs, True) == T0
        for i in range(1, 6):
            assert _pass(w, T0 + timedelta(minutes=5 * i), hs, True) == T0, hs


def test_evening_clock_replaced_by_sleep_pin():
    w = _world()
    _pass(w, T0 - timedelta(hours=2), "home_evening", True)
    ts = T0 + timedelta(minutes=30)
    assert _pass(w, ts, "sleep", True) == ts


def test_fast_run_in_sleep_pins_only_its_zone():
    w = _world()
    _pass(w, T0, "sleep", True)
    z1 = w.zm.zones["zone_1"].continuous_occupied_since
    t2 = T0 + timedelta(minutes=5)
    _pass(w, t2, "sleep", True, zone_ids={"zone_2"})
    assert w.zm.zones["zone_1"].continuous_occupied_since == z1 == T0


def test_golden_replay_has_sleep_pin_delta():
    """D1b anchor: the pin actually changes the golden (normaliser not vacuous)."""
    golden = R.load_golden()["passes"]
    got = R.run_replay()
    deltas = [(o["_pass"]["n"], z) for g, o in zip(golden, got)
              for z in o["zones"]
              if o["zones"][z]["continuous_occupied_since"]
              != g["zones"][z]["continuous_occupied_since"]]
    assert deltas, "sleep pin produced no golden delta"


# ---------------------------------------------------------------------------
# The real decision: producer pass, then HVACCoordinator's S1/D6 block
# ---------------------------------------------------------------------------

ENT = "climate.test_zone_1"
LIMIT_H = 4  # live value at both houses


@pytest.fixture(autouse=True, scope="module")
def _scoped():
    baseline = H.snapshot_shims()
    try:
        yield
    finally:
        H.restore_shims(baseline)


class _Clock:
    """Real dt_util with a settable now()."""

    def __init__(self, real):
        self._real = real
        self.t = T0

    def now(self, *_a):
        return self.t

    def utcnow(self):
        return self.t

    def __getattr__(self, name):
        return getattr(self._real, name)


class _House:
    """One real HVACCoordinator; zone_1 holds one bedroom whose sensor is
    stuck on and which nothing else confirms (no presence coordinator)."""

    def __init__(self, monkeypatch):
        from homeassistant.util import dt as real_dt
        self.mods = H.load_real()
        self.clock = _Clock(real_dt)
        for host in ("hvac", "hvac_zones"):
            monkeypatch.setattr(self.mods[host], "dt_util", self.clock)
        self.boot()

    def boot(self, snapshot=None):
        self.coord, self.hass = H.make_coord(self.mods)
        self.coord._max_occupancy_hours = LIMIT_H
        self.coord._energy_constraint_mode = "normal"
        self.coord.set_d5_enabled(False)
        entry, self.room = R._Entry("bed1", "bedroom"), R._RoomCoord()

        class _CEs:
            def async_entries(self, _dom):
                return [entry]

        self.hass.config_entries = _CEs()
        self.hass.data.setdefault(R.DOMAIN, {})[entry.entry_id] = self.room
        self.hass.data[R.DOMAIN].pop("coordinator_manager", None)
        self.zm = self.coord.zone_manager
        self.zone = self.zm.zones["zone_1"]
        self.zone.rooms = ["bed1"]
        if snapshot is not None:
            assert self.zm.restore_state_snapshot(snapshot) >= 1

    def produce(self, now, hs):
        self.clock.t = now
        self.room.active, self.room.ev = True, now
        self.room.onset = self.room.onset or now
        self.room.data = {"occupied": True}
        self.coord._house_state = hs
        self.zm.update_room_conditions(
            house_state=hs, entry_dwell_s=0.0, return_window_s=600.0)
        assert self.zone.any_room_hvac_occupied is True

    def tick(self, now, hs):
        """One cycle in production order. True = zone_1 was sent to Away."""
        self.produce(now, hs)
        return self.decide()

    def decide(self):
        self.hass.services.calls.clear()
        asyncio.run(self.coord._apply_house_state_presets())
        return bool(H.preset_writes(self.hass, ENT, "away"))

    def night(self, hours=7.5):
        """home_night at 22:00, then Sleep to 06:00. Returns the last Sleep pass."""
        assert self.tick(T0, "home_night") is False
        t = T0 + timedelta(minutes=30)
        end = t + timedelta(hours=hours)
        while t <= end:
            assert self.tick(t, "sleep") is False, t
            last, t = t, t + timedelta(minutes=30)
        return last


@pytest.fixture
def house(monkeypatch):
    return _House(monkeypatch)


def test_wake_does_not_force_away_after_sleep(house):
    last = house.night()
    for k in range(1, 4):
        assert house.tick(last + timedelta(minutes=5 * k), "waking") is False
    assert house.tick(last + timedelta(minutes=20), "home_day") is False


def test_stuck_sensor_released_limit_after_wake(house):
    last = house.night()
    assert house.tick(last + timedelta(minutes=5), "waking") is False
    limit = last + timedelta(hours=LIMIT_H)
    assert house.tick(limit - timedelta(minutes=5), "home_day") is False
    assert house.tick(limit, "home_day") is False      # strictly more than the limit
    assert house.tick(limit + timedelta(minutes=5), "home_day") is True


def test_restart_into_waking_uses_last_sleep_pin(house):
    last = house.night()
    snap = house.zm.get_state_snapshot()
    house.boot(snapshot=snap)
    assert house.zone.continuous_occupied_since == last
    # Boot seeds the house state directly; no sleep exit is ever seen.
    assert house.tick(last + timedelta(minutes=20), "waking") is False
    assert house.tick(last + timedelta(hours=LIMIT_H, minutes=5), "home_day") is True


@pytest.mark.parametrize("state", ["away", "home_day"])
def test_sleep_exit_to_away_and_forced_home_day(house, state):
    last = house.night()
    went_away = house.tick(last + timedelta(minutes=5), state)
    assert house.zone.continuous_occupied_since == last
    assert went_away is (state == "away")  # Away only because the house is Away


def test_repeated_sleep_then_day_still_fires_after_limit(house):
    t = T0
    for _ in range(4):
        assert house.tick(t, "sleep") is False
        last, t = t, t + timedelta(minutes=10)
        assert house.tick(t, "waking") is False
        t += timedelta(minutes=10)
    assert house.tick(last + timedelta(hours=LIMIT_H, minutes=5), "home_day") is True


def test_d6_sleep_skip_kept(house):
    """The skip in D6 itself still holds if the clock is ever old in Sleep."""
    house.produce(T0, "sleep")
    house.zone.continuous_occupied_since = T0 - timedelta(hours=LIMIT_H + 1)
    assert house.decide() is False
    house.coord._house_state = "home_day"              # positive control
    assert house.decide() is True
