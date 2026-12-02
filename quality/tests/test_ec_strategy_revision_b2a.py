"""EC energy strategy revision — build 2 part A: R2 zero-fire trip-wire +
fire check.

Plan: docs/planning/PLANNING_ec_energy_strategy_revision.md F6 (fire check,
zero-fire trip-wire). Invariant under test: for each winter pre-dawn window
R2 targets, if the LAST decision evaluation before the window start had an
unavailable buffer-need forecast (forecast_missing /
forecast_insufficient_history / forecast_stale) while "Size Overnight Grid
Fill" is ON, exactly ONE trip-wire summary is queued for that night; a
sized night, the switch OFF, or another source queues none. The night's
sized-evaluation count is exposed as a status attribute.

Drives the REAL `BatteryStrategy.determine_mode` (the method that contains
the stamp → tally call) against the REAL `TOURateEngine`. The EC-side
drain (`_buffer_need_tripwire_tick` in `_decision_cycle_body`) is anchored
in test_ec_outage_ledger.py::test_cycle_body_runs_buffer_need_tripwire.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from test_ec_strategy_revision_b1 import _make, _push  # noqa: E402

_D1_2100 = datetime(2026, 12, 1, 21, 0)
_D2_0300 = datetime(2026, 12, 2, 3, 0)
_D2_0500 = datetime(2026, 12, 2, 5, 0)   # window start (winter mid_peak)
_D2_0505 = datetime(2026, 12, 2, 5, 5)
_D2_START = "2026-12-02T05:00:00"


@pytest.fixture(autouse=True)
def _as_local_identity(monkeypatch):
    from homeassistant.util import dt as dt_util

    monkeypatch.setattr(dt_util, "as_local", lambda d: d, raising=False)
    yield


def _night(strat, pre_ticks, close_ticks=(_D2_0500,)):
    for t in pre_ticks:
        strat.determine_mode("off_peak", "winter", now=t)
    for t in close_ticks:
        strat.determine_mode("mid_peak", "winter", now=t)


def test_r2_tripwire_fires_once_when_forecast_missing_at_window_start():
    strat, _ = _make()
    _night(strat, (_D1_2100, _D2_0300), (_D2_0500, _D2_0505))
    assert strat._r2_tripwire_pending == [{
        "window_start": _D2_START, "sized_evaluations": 0,
        "unavailable_evaluations": 2, "last_source": "forecast_missing",
        "alerted": True,
    }]
    assert strat.get_status()["buffer_need_last_night"]["alerted"] is True


@pytest.mark.parametrize("kwh,days,age,src", [
    (8.0, 2, timedelta(0), "forecast_insufficient_history"),
    (None, 14, timedelta(0), "forecast_insufficient_history"),
    (8.0, 14, timedelta(days=2, seconds=1), "forecast_stale"),
])
def test_r2_tripwire_fires_for_each_unavailable_source(kwh, days, age, src):
    strat, _ = _make()
    _push(strat, _D2_0300, kwh=kwh, days=days, age=age)
    _night(strat, (_D2_0300,))
    assert len(strat._r2_tripwire_pending) == 1
    assert strat._r2_tripwire_pending[0]["last_source"] == src


def test_r2_tripwire_silent_for_other_window_source():
    """`forecast_other_window` is not one of the three named sources."""
    strat, _ = _make()
    _push(strat, _D2_0300, key=("winter", 17, 21))
    _night(strat, (_D2_0300,))
    assert strat._r2_tripwire_pending == []
    assert strat.get_status()["buffer_need_last_night"]["last_source"] == (
        "forecast_other_window"
    )


def test_r2_sized_night_counts_and_no_alert():
    strat, _ = _make()
    _push(strat, _D1_2100)
    strat.determine_mode("off_peak", "winter", now=_D1_2100)
    _push(strat, _D2_0300)
    strat.determine_mode("off_peak", "winter", now=_D2_0300)
    st = strat.get_status()
    assert st["buffer_need_sized_evaluations_tonight"] == 2
    strat.determine_mode("mid_peak", "winter", now=_D2_0500)
    assert strat._r2_tripwire_pending == []
    st = strat.get_status()
    assert st["buffer_need_last_night"] == {
        "window_start": _D2_START, "sized_evaluations": 2,
        "unavailable_evaluations": 0, "last_source": "need", "alerted": False,
    }
    assert st["buffer_need_sized_evaluations_tonight"] == 0


def test_r2_recovered_before_start_no_alert():
    """Missing at 21:00, sized at 03:00 → the window started sized."""
    strat, _ = _make()
    strat.determine_mode("off_peak", "winter", now=_D1_2100)
    _push(strat, _D2_0300)
    _night(strat, (_D2_0300,))
    assert strat._r2_tripwire_pending == []
    assert strat._r2_last_night["unavailable_evaluations"] == 1
    assert strat._r2_last_night["sized_evaluations"] == 1


def test_r2_tripwire_silent_when_switch_off_all_night():
    strat, _ = _make()
    strat._buffer_need_enabled = False
    _night(strat, (_D1_2100, _D2_0300))
    assert strat._r2_tripwire_pending == []
    assert strat._r2_last_night["last_source"] == "disabled"


def test_r2_tripwire_silent_when_switch_turned_off_before_start():
    """Failing while ON, switched OFF between the last evaluation and the
    window start → no notice (the switch-ON conjunct alone)."""
    strat, _ = _make()
    strat.determine_mode("off_peak", "winter", now=_D2_0300)
    strat._buffer_need_enabled = False
    strat.determine_mode("mid_peak", "winter", now=_D2_0500)
    assert strat._r2_tripwire_pending == []
    assert strat._r2_last_night["last_source"] == "forecast_missing"
    assert strat._r2_last_night["alerted"] is False


def test_r2_one_notice_per_night_across_two_nights():
    strat, _ = _make()
    _night(strat, (_D2_0300,), (_D2_0500, _D2_0505))
    _night(
        strat, (datetime(2026, 12, 3, 3, 0),),
        (datetime(2026, 12, 3, 5, 0), datetime(2026, 12, 3, 6, 0)),
    )
    assert [p["window_start"] for p in strat._r2_tripwire_pending] == [
        _D2_START, "2026-12-03T05:00:00",
    ]


def test_r2_no_tally_outside_winter_predawn():
    """Summer target window → R2 not sizing → nothing tallied or queued."""
    strat, _ = _make()
    strat.determine_mode("off_peak", "summer", now=datetime(2026, 7, 15, 9, 0))
    strat.determine_mode("mid_peak", "summer", now=datetime(2026, 7, 15, 14, 0))
    assert strat._r2_night is None
    assert strat._r2_tripwire_pending == []
    assert strat._r2_last_night is None
