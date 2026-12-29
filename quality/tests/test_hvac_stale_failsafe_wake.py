"""HVAC-STALE-FAILSAFE-WAKE-AWAY-1: the stale-occupancy clock is pinned
while the house is in Sleep. Drives the real ZoneManager.update_room_conditions
(world from the golden replay harness)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import _hvac_ev_shadow_replay as R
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


def test_wake_does_not_force_away_after_sleep():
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
