"""URA-V9-DASHBOARD-1 D1.2 — `schedule_today` on EnergyTOUPeriodSensor.

Oracles are hand-written from the PEC 2026 tariff tables (not derived from
the engine). The sensor test drives the REAL
`EnergyTOUPeriodSensor.extra_state_attributes` (wire-in anchor).
"""
from __future__ import annotations

import json
import types
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from custom_components.universal_room_automation.const import DOMAIN
from custom_components.universal_room_automation.domain_coordinators.energy_tou import (
    TOURateEngine,
)

_CHI = ZoneInfo("America/Chicago")
_FIXTURE = Path(__file__).parent / "fixtures" / "tou_rates_live_pec_2026.json"

OFF = 0.043481


def _row(start, end, period, rate):
    return {"start": start, "end": end, "period": period, "rate": rate}


def test_tou_schedule_today_summer():
    eng = TOURateEngine()
    got = eng.get_today_schedule(datetime(2026, 7, 15, 11, 23, tzinfo=_CHI))
    assert got == [
        _row("00:00", "14:00", "off_peak", OFF),
        _row("14:00", "16:00", "mid_peak", 0.093169),
        _row("16:00", "20:00", "peak", 0.161843),
        _row("20:00", "21:00", "mid_peak", 0.093169),
        _row("21:00", "24:00", "off_peak", OFF),
    ]


def test_tou_schedule_today_winter():
    eng = TOURateEngine()
    got = eng.get_today_schedule(datetime(2026, 12, 5, 8, 0, tzinfo=_CHI))
    assert got == [
        _row("00:00", "05:00", "off_peak", OFF),
        _row("05:00", "09:00", "mid_peak", 0.086442),
        _row("09:00", "17:00", "off_peak", OFF),
        _row("17:00", "21:00", "mid_peak", 0.086442),
        _row("21:00", "24:00", "off_peak", OFF),
    ]


def test_tou_schedule_today_shoulder_top_is_mid_peak():
    eng = TOURateEngine()
    got = eng.get_today_schedule(datetime(2026, 4, 2, 23, 59, tzinfo=_CHI))
    assert got == [
        _row("00:00", "17:00", "off_peak", OFF),
        _row("17:00", "21:00", "mid_peak", 0.086442),
        _row("21:00", "24:00", "off_peak", OFF),
    ]


def test_tou_schedule_today_file_tariff_with_gaps_is_off_peak():
    """A loaded tariff whose winter off_peak lists only 00-05: the unlisted
    hours are off_peak (as `get_current_period`), merged into runs, at the
    file's own rates (not PEC's)."""
    data = json.loads(_FIXTURE.read_text())
    w = data["seasons"]["winter"]["periods"]
    w["off_peak"]["hours"] = [[0, 5]]
    w["off_peak"]["import_rate"] = 0.031
    w["mid_peak"]["import_rate"] = 0.2
    eng = TOURateEngine._from_parsed_data(data, "t.json", "t.json")
    assert eng.file_status == "ok", eng.rejection_errors
    got = eng.get_today_schedule(datetime(2026, 1, 20, 12, 0, tzinfo=_CHI))
    assert got == [
        _row("00:00", "05:00", "off_peak", 0.031),
        _row("05:00", "09:00", "mid_peak", 0.2),
        _row("09:00", "17:00", "off_peak", 0.031),
        _row("17:00", "21:00", "mid_peak", 0.2),
        _row("21:00", "24:00", "off_peak", 0.031),
    ]
    # Each run agrees with the live period at its first minute.
    for r in got:
        h = int(r["start"][:2])
        assert eng.get_current_period(datetime(2026, 1, 20, h, 0, tzinfo=_CHI)) == r["period"]


def test_tou_schedule_today_boundary_minute():
    """Winter 16:59 is off_peak and 17:00 starts the evening mid_peak run.
    The schedule's boundary agrees with the live period on both sides of
    the minute, and the table does not change across it."""
    eng = TOURateEngine()
    w = datetime(2026, 12, 5, 16, 59, tzinfo=_CHI)
    w2 = datetime(2026, 12, 5, 17, 0, tzinfo=_CHI)
    assert eng.get_current_period(w) == "off_peak"
    assert eng.get_current_period(w2) == "mid_peak"
    sched = eng.get_today_schedule(w)
    assert {"start": "17:00", "end": "21:00", "period": "mid_peak", "rate": 0.086442} in sched
    assert sched == eng.get_today_schedule(w2)
    # Last minute of the day still yields today's table, ending 24:00.
    late = eng.get_today_schedule(datetime(2026, 12, 5, 23, 59, tzinfo=_CHI))
    assert late[-1] == _row("21:00", "24:00", "off_peak", OFF)
    assert late[0]["start"] == "00:00"


def test_tou_schedule_today_on_sensor_and_unrecorded():
    """Wire-in: the REAL sensor property publishes the engine's day table."""
    from custom_components.universal_room_automation import sensor as sensor_mod

    eng = TOURateEngine()
    energy = types.SimpleNamespace(tou_engine=eng, tou_period="off_peak")
    hass = types.SimpleNamespace(data={DOMAIN: {
        "coordinator_manager": types.SimpleNamespace(coordinators={"energy": energy}),
    }})
    fake_self = types.SimpleNamespace(hass=hass)
    from homeassistant.util import dt as real_dt
    fixed = datetime(2026, 7, 15, 11, 0, tzinfo=_CHI)
    # Also pin the dt object the engine itself holds: a sibling file can swap
    # homeassistant.util.dt after energy_tou was imported.
    engine_dt = TOURateEngine.get_today_schedule.__globals__["dt_util"]
    with patch.object(real_dt, "now", return_value=fixed), \
            patch.object(engine_dt, "now", return_value=fixed):
        attrs = sensor_mod.EnergyTOUPeriodSensor.extra_state_attributes.fget(fake_self)
    assert attrs["schedule_today"][2] == _row("16:00", "20:00", "peak", 0.161843)
    assert len(attrs["schedule_today"]) == 5
    assert "schedule_today" in sensor_mod.EnergyTOUPeriodSensor._unrecorded_attributes
