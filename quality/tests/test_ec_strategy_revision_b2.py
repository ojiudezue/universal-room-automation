"""EC energy strategy revision — build 2: R3b summer peak export (DTG),
peak guard, RTE 0.85, R2 margin 1.4 + R2 shortfall trip-wire.

Plan: docs/planning/PLANNING_ec_energy_strategy_revision.md REV 3/REV 4.
Falsifiable invariant (I-3): the DTG switch is desired ON only inside a
summer `peak` hour with this tick's export_planned_today True and SOC above
the stop level + 1 (stop = max(reserve, export floor, inclement tick floor,
remaining-need %)); every other tick, every early return, every cycle
exception and unload drive it OFF.

Every expected number is a HAND-DERIVED literal (arithmetic in comments).
Constants used in the derivations: sqrt(0.85) = 0.9219544; capacity 40 kWh
→ sqrt(RTE) x cap = 36.878 kWh per 100 %. PEC summer: peak 16-20 0.161843,
off-peak 0.043481, delivery 0.022546 + transmission 0.020688 (PEC TCOS,
tariff effective 2026-10-01). Wear-gate spread (export credit = import
rate today) = 16.1843 - (4.3481+2.2546+2.0688)/0.85 = 16.1843 - 10.2018 =
5.9825 c/kWh.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from test_ec_strategy_revision_b1 import (  # noqa: F401 (bootstrap + harness)
    _BPW,
    _NET,
    _make,
    _push,
    _reserve,
    _as_local_identity,
)
from custom_components.universal_room_automation.domain_coordinators import (  # noqa: E402
    energy_const as ec_k,
)
from custom_components.universal_room_automation.domain_coordinators.energy_dtg import (  # noqa: E402
    DtgReconciler,
)

_JUL15_0900 = datetime(2026, 7, 15, 9, 0)    # Wednesday, summer off-peak
_JUL15_1700 = datetime(2026, 7, 15, 17, 0)   # summer peak
_DAY = date(2026, 7, 15)
_HOURLY = {16: 2.0, 17: 2.0, 18: 2.0, 19: 2.0}


def _summer(soc=80.0, *, cap=90, hourly=_HOURLY, net_w="-5000", batt_w="7000",
            today_kwh="60", tomorrow_kwh="60", now=_JUL15_1700):
    """Export-ready summer strategy. Battery raw sensor is positive =
    discharging (negated by the property): raw 7000 → battery_power_w
    -7000 → live net load = (-5000 + 7000)/1000 = 2.0 kW."""
    strat, hass = _make(soc=soc, cap=cap, today_kwh=today_kwh,
                        tomorrow_kwh=tomorrow_kwh)
    hass.set_state(_NET, net_w, attributes={"unit_of_measurement": "W"})
    hass.set_state(_BPW, batt_w, attributes={"unit_of_measurement": "W"})
    strat._peak_export_enabled = True
    strat._dtg_configured = True
    strat._dtg_leg_healthy = True
    strat.set_peak_export_forecast(now.date(), dict(hourly) if hourly else None,
                                   14, now)
    return strat, hass


# ===========================================================================
# RTE 0.85 + R2 margin default 1.4 (operator 2026-12-02)
# ===========================================================================


def test_need_arithmetic_at_rte_085():
    """Shipped constants (RTE 0.85, margin 1.4): 8 kWh pre-dawn window →
    10 + 1.4*8/36.878*100 = 10 + 30.370 = 40.37 → 41."""
    strat, _ = _make()
    now = datetime(2026, 12, 1, 21, 0)
    _push(strat, now)
    assert strat._buffer_need_margin == pytest.approx(1.4)
    assert strat.effective_peak_buffer_target(now, "off_peak") == 41


def test_buffer_need_margin_default_is_1_4():
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    strat, _ = _make()
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = strat
    ec.set_buffer_need_margin(None)
    assert strat._buffer_need_margin == pytest.approx(1.4)


# ===========================================================================
# R2 shortfall trip-wire
# ===========================================================================

_D1_2100 = datetime(2026, 12, 1, 21, 0)
_D2_0300 = datetime(2026, 12, 2, 3, 0)
_D2_0500 = datetime(2026, 12, 2, 5, 0)


def _sized_night(soc_in_window=10.0, import_w="2000", ticks=None):
    strat, hass = _make()
    hass.set_state(_BPW, "0", attributes={"unit_of_measurement": "W"})
    _push(strat, _D1_2100)
    strat.determine_mode("off_peak", "winter", now=_D1_2100)
    _push(strat, _D2_0300)
    strat.determine_mode("off_peak", "winter", now=_D2_0300)
    strat.determine_mode("mid_peak", "winter", now=_D2_0500)  # close → watch
    hass.set_state(_NET, import_w, attributes={"unit_of_measurement": "W"})
    hass.set_state("sensor.test_b1_battery_soc", str(soc_in_window))
    for t in ticks or (datetime(2026, 12, 2, 5, 30), datetime(2026, 12, 2, 6, 0),
                       datetime(2026, 12, 2, 6, 5)):
        strat.determine_mode("mid_peak", "winter", now=t)
    strat.determine_mode("off_peak", "winter", now=datetime(2026, 12, 2, 9, 0))
    return strat


def test_shortfall_recorded_and_queued_once():
    """05:30 seeds last_ts; 06:00 adds 2 kW x min(1800, 600)s = 0.3333 kWh;
    06:05 adds 2 kW x 300 s = 0.1667 → 0.50 kWh; closes at 09:00."""
    strat = _sized_night()
    assert strat._r2_shortfall_pending == [strat._r2_last_shortfall]
    s = strat._r2_last_shortfall
    assert s["shortfall_kwh"] == pytest.approx(0.50)
    assert s["window_start"] == "2026-12-02T05:00:00"
    assert s["floor_ticks"] == 2
    assert strat.get_status()["buffer_need_last_shortfall"] == s
    assert strat._r2_shortfall_watch is None


@pytest.mark.parametrize("import_w,expect", [("500", False), ("600", True)])
def test_shortfall_import_threshold_boundary(import_w, expect):
    """IMPORT_KW 0.5 is strict: 0.5 kW → nothing, 0.6 kW → shortfall."""
    strat = _sized_night(import_w=import_w)
    assert bool(strat._r2_shortfall_pending) is expect


@pytest.mark.parametrize("soc,expect", [(11.0, True), (12.0, False)])
def test_shortfall_soc_tolerance_boundary(soc, expect):
    """reserve 10 + tol 1: SOC 11 counts as at the floor, 12 does not."""
    strat = _sized_night(soc_in_window=soc)
    assert bool(strat._r2_shortfall_pending) is expect


def test_shortfall_step_capped():
    """Two ticks 2 h apart: step capped at 600 s → 2 x 600/3600 = 0.33."""
    strat = _sized_night(ticks=(datetime(2026, 12, 2, 5, 30),
                                datetime(2026, 12, 2, 7, 30)))
    assert strat._r2_last_shortfall["shortfall_kwh"] == pytest.approx(0.33)


def test_shortfall_requires_r2_sized_window():
    """Forecast never pushed → the window was not sized → no watch."""
    strat, hass = _make(soc=10.0)
    hass.set_state(_NET, "3000", attributes={"unit_of_measurement": "W"})
    hass.set_state(_BPW, "0", attributes={"unit_of_measurement": "W"})
    for t in (_D2_0300,):
        strat.determine_mode("off_peak", "winter", now=t)
    for t in (_D2_0500, datetime(2026, 12, 2, 6, 0), datetime(2026, 12, 2, 6, 5)):
        strat.determine_mode("mid_peak", "winter", now=t)
    strat.determine_mode("off_peak", "winter", now=datetime(2026, 12, 2, 9, 0))
    assert strat._r2_shortfall_watch is None
    assert strat._r2_shortfall_pending == []


# ===========================================================================
# R3b export_planned_today — every leg
# ===========================================================================


def test_export_planned_all_legs_true():
    strat, _ = _summer(now=_JUL15_0900)
    strat.determine_mode("off_peak", "summer", now=_JUL15_0900)
    assert (strat._tick_export_planned, strat._tick_export_reason) == (True, "planned")
    assert strat.get_status()["peak_export_planned"] is True


@pytest.mark.parametrize("attr,value,reason", [
    ("_peak_export_enabled", False, "disabled"),
    ("_dtg_configured", False, "dtg_not_configured"),
    ("_dtg_leg_healthy", False, "dtg_leg_unhealthy"),
])
def test_export_not_planned_per_flag_leg(attr, value, reason):
    strat, _ = _summer(now=_JUL15_0900)
    setattr(strat, attr, value)
    strat.determine_mode("off_peak", "summer", now=_JUL15_0900)
    assert (strat._tick_export_planned, strat._tick_export_reason) == (False, reason)


@pytest.mark.parametrize("wear,expect", [(5.9, True), (6.0, False)])
def test_export_wear_gate_boundary(wear, expect):
    """Spread 5.9825 c/kWh (module docstring; 6.0717 under the old TCOS
    0.019930, so wear 6.0 passed then and blocks now)."""
    strat, _ = _summer(now=_JUL15_0900)
    strat._wear_cost_cents = wear
    strat.determine_mode("off_peak", "summer", now=_JUL15_0900)
    assert strat._tick_export_planned is expect


def test_export_not_planned_soc_untrusted():
    strat, _ = _summer(now=_JUL15_0900)
    strat._tick_soc_source = "cloud_fallback"
    dec = SimpleNamespace(hold_depth="allow_discharge", tier="none",
                          preonset_target=None, grid_precharge=False)
    assert strat._evaluate_export_plan(_JUL15_0900, 80.0, dec) == (False, "soc_untrusted")


@pytest.mark.parametrize("field,value", [
    ("hold_depth", "partial_hold"), ("hold_depth", "full_hold"),
    ("tier", "watch"), ("tier", "warn"), ("preonset_target", 80),
    ("grid_precharge", True),
])
def test_dtg_never_under_inclement_hold(field, value):
    strat, _ = _summer(now=_JUL15_0900)
    strat._tick_soc_source = "envoy"
    base = dict(hold_depth="allow_discharge", tier="none",
                preonset_target=None, grid_precharge=False)
    base[field] = value
    assert strat._evaluate_export_plan(
        _JUL15_0900, 80.0, SimpleNamespace(**base),
    ) == (False, "inclement")


@pytest.mark.parametrize("now", [
    datetime(2026, 9, 30, 21, 0),   # summer, no peak hour left today
    datetime(2026, 10, 1, 9, 0),    # shoulder
    datetime(2026, 12, 2, 9, 0),    # winter
    datetime(2026, 5, 31, 21, 0),   # shoulder eve of summer
])
def test_export_not_planned_without_summer_peak_today(now):
    strat, _ = _summer(now=now)
    strat.determine_mode("off_peak", strat._tou.get_season(now), now=now)
    assert (strat._tick_export_planned, strat._tick_export_reason) == (
        False, "no_summer_peak_today")


# ===========================================================================
# Fill seam + gate
# ===========================================================================


@pytest.mark.parametrize("cap,summer_target,expect", [
    (90, 100, 100),   # REV 4 option A: solar target 100 regardless of cap
    (100, 100, 100),
    (90, 85, 85),     # the summer export target is the solar target
])
def test_fill_target_is_min_cap_summer(cap, summer_target, expect):
    strat, _ = _summer(cap=cap, now=_JUL15_0900)
    strat._summer_buffer_target = summer_target
    strat.determine_mode("off_peak", "summer", now=_JUL15_0900)
    assert strat.effective_peak_buffer_target(_JUL15_0900, "off_peak") == expect


def test_no_fill_when_export_disabled():
    strat, _ = _summer(cap=90, now=_JUL15_0900)
    strat._summer_buffer_target = 85
    strat._peak_export_enabled = False
    strat.determine_mode("off_peak", "summer", now=_JUL15_0900)
    assert strat.effective_peak_buffer_target(_JUL15_0900, "off_peak") == 90


def test_midpeak_continuation_never_reads_export_target():
    strat, _ = _summer(cap=90, now=_JUL15_0900)
    strat._summer_buffer_target = 85
    strat.determine_mode("off_peak", "summer", now=_JUL15_0900)
    assert strat._tick_export_planned is True
    assert strat.effective_peak_buffer_target(_JUL15_0900, "mid_peak") == 90


def test_no_fill100_when_target_window_shoulder():
    """Planned flag forced True, but Sep 30 21:00's target window is Oct 1
    17:00 (shoulder) → no export fill (I-4 per-window season)."""
    strat, _ = _summer(now=datetime(2026, 9, 30, 21, 0))
    strat._summer_buffer_target = 85
    strat._tick_export_planned = True
    assert strat._export_fill_applies(datetime(2026, 9, 30, 21, 0), "off_peak") is False
    assert strat.effective_peak_buffer_target(
        datetime(2026, 9, 30, 21, 0), "off_peak") == 90


def test_fill_gate_opens_on_good_summer_day_when_export_planned():
    """Good solar day (moderate class: 60 kWh) closes the forecast gate;
    with export planned it opens (rung classifier decides next)."""
    strat, _ = _summer(now=_JUL15_0900)
    strat.determine_mode("off_peak", "summer", now=_JUL15_0900)
    assert strat._tick_export_planned is True
    assert strat._arb_last_gate_outcome != "closed_forecast"


def test_fill_gate_unchanged_when_export_not_planned():
    strat, _ = _summer(now=_JUL15_0900)
    strat._peak_export_enabled = False
    strat.determine_mode("off_peak", "summer", now=_JUL15_0900)
    assert strat._arb_last_gate_outcome == "closed_forecast"


def test_recheck_passes_when_export_planned():
    strat, _ = _summer(now=_JUL15_0900)
    strat._tick_export_planned = True
    assert strat._recheck_forecast_on_charge_entry(_JUL15_0900) is True
    strat._tick_export_planned = False
    assert strat._recheck_forecast_on_charge_entry(_JUL15_0900) is False


# ===========================================================================
# DTG desire + peak guard (stop level)
# ===========================================================================


def test_dtg_desired_on_in_peak():
    """REV 6 sum form, margin 2.0. 17:00: hours 17,18,19 (frac 1 each),
    forecast 2.0 each → 6.0 kWh. need% = ceil(6.0 x 2.0 / 36.878 x 100) =
    ceil(32.54) = 33. stop = max(floor 20, reserve 10 + 33) = 43. SOC 80 >
    44 → ON."""
    strat, _ = _summer()
    strat.determine_mode("peak", "summer", now=_JUL15_1700)
    assert strat._tick_dtg_desired == (True, 43, "export")
    st = strat.get_status()
    assert (st["dtg_desired"], st["dtg_stop_level"]) == (True, 43)


def test_stop_fixed_for_the_day_and_no_rearm():
    """The stop computed at 17:00 (43) is HELD: a later tick with a much
    larger forecast (5 kWh/h → would be 10 + ceil(10 x 2.0 / 36.878 x 100)
    = 10 + 55 = 65) still uses 43. Reaching the stop ends the day: a later
    SOC 60 does not re-arm. The next day recomputes."""
    strat, _ = _summer()
    assert strat.dtg_desired(_JUL15_1700, True, 80.0) == (True, 43, "export")
    t18 = datetime(2026, 7, 15, 18, 0)
    strat.set_peak_export_forecast(_DAY, {16: 5.0, 17: 5.0, 18: 5.0, 19: 5.0}, 14, t18)
    assert strat.dtg_desired(t18, True, 70.0) == (True, 43, "export")
    assert strat.dtg_desired(t18, True, 44.0) == (False, 43, "at_stop_level")
    t1830 = datetime(2026, 7, 15, 18, 30)
    assert strat.dtg_desired(t1830, True, 60.0) == (False, 43, "stop_reached_today")
    t16 = datetime(2026, 7, 16, 17, 0)
    strat.set_peak_export_forecast(date(2026, 7, 16), dict(_HOURLY), 14, t16)
    assert strat.dtg_desired(t16, True, 80.0) == (True, 43, "export")


@pytest.mark.parametrize("attr,value,expect", [
    ("_peak_export_floor", 55, 55),     # export floor raised mid-window
    ("_tick_reserve_floor", 50, 50),    # inclement floor raised mid-window
    ("reserve_soc", 47, 47),            # reserve raised mid-window
    ("_peak_export_floor", 30, 43),     # below the held stop: held wins
])
def test_held_stop_respects_floors_raised_in_window(attr, value, expect):
    """Fix-up D-MED-2: held 43 at 17:00; a floor raised at 18:00 raises the
    effective stop to that floor (never below the held 43)."""
    strat, _ = _summer()
    assert strat.dtg_desired(_JUL15_1700, True, 80.0) == (True, 43, "export")
    setattr(strat, attr, value)
    t18 = datetime(2026, 7, 15, 18, 0)
    assert strat.dtg_desired(t18, True, 80.0) == (True, expect, "export")


def test_stop_recomputed_from_remaining_window_after_restart():
    """A fresh strategy (restart) at 18:30: 18 counts 0.5 → 1.0 + 2.0 =
    3.0 kWh → ceil(3.0 x 2.0 / 36.878 x 100) = ceil(16.27) = 17 → stop
    max(20, 10 + 17) = 27 (no persistence)."""
    strat, _ = _summer()
    t = datetime(2026, 7, 15, 18, 30)
    assert strat.dtg_desired(t, True, 80.0) == (True, 27, "export")


def test_stop_level_current_hour_prorated():
    """17:30: 17 counts 0.5 → 1 + 2 + 2 = 5 kWh → ceil(5 x 2.0 / 36.878 x
    100) = ceil(27.12) = 28 → stop 10 + 28 = 38 (floor 10)."""
    strat, _ = _summer()
    strat._peak_export_floor = 10
    assert strat.export_stop_level(datetime(2026, 7, 15, 17, 30)) == (38, "ok")


@pytest.mark.parametrize("reserve,floor,tick_floor,expect", [
    (10, 60, None, 60),   # floor extreme wins over reserve + need 43
    (30, 10, None, 63),   # reserve is NOT usable: 30 + 33
    (10, 10, 50, 50),     # inclement tick floor wins over 43
    (10, 10, None, 43),   # reserve + need wins
])
def test_stop_level_config_extremes(reserve, floor, tick_floor, expect):
    strat, _ = _summer()
    strat.reserve_soc = reserve
    strat._peak_export_floor = floor
    strat._tick_reserve_floor = tick_floor
    assert strat.export_stop_level(_JUL15_1700) == (expect, "ok")


def test_stop_overshoot_allowance(monkeypatch):
    """Rung-1 DTG_STOP_OVERSHOOT_PCT is added to reserve + need: 2 → 45."""
    import importlib
    from custom_components.universal_room_automation.domain_coordinators.energy_battery import (
        BatteryStrategy,
    )
    _live_k = importlib.import_module(
        BatteryStrategy.__module__.rsplit(".", 1)[0] + ".energy_const")
    monkeypatch.setattr(_live_k, "DTG_STOP_OVERSHOOT_PCT", 2)
    strat, _ = _summer()
    assert strat.export_stop_level(_JUL15_1700) == (45, "ok")


@pytest.mark.parametrize("soc,expect", [
    (44.0, (False, 43, "at_stop_level")),   # stop + 1
    (45.0, (True, 43, "export")),
])
def test_soc_just_above_stop_boundary(soc, expect):
    strat, _ = _summer()
    assert strat.dtg_desired(_JUL15_1700, True, soc) == expect


@pytest.mark.parametrize("hourly,why", [
    (None, "export_forecast_missing"),
    ({16: 2.0, 17: 2.0}, "export_forecast_missing"),   # hour 18 missing
])
def test_dtg_off_when_guard_inputs_missing(hourly, why):
    strat, _ = _summer(hourly=hourly)
    strat.determine_mode("peak", "summer", now=_JUL15_1700)
    assert strat._tick_dtg_desired == (False, None, why)


def test_dtg_off_when_forecast_stale_or_other_day():
    strat, _ = _summer()
    strat.set_peak_export_forecast(date(2026, 7, 14), dict(_HOURLY), 14, _JUL15_1700)
    assert strat.dtg_desired(_JUL15_1700, True, 80.0)[0] is False
    strat.set_peak_export_forecast(_DAY, dict(_HOURLY), 2, _JUL15_1700)
    assert strat.dtg_desired(_JUL15_1700, True, 80.0)[0] is False


@pytest.mark.parametrize("now,period,season", [
    (datetime(2026, 7, 15, 15, 59), "mid_peak", "summer"),
    (datetime(2026, 7, 15, 20, 0), "mid_peak", "summer"),
    (datetime(2026, 7, 15, 21, 0), "off_peak", "summer"),
    (datetime(2026, 10, 1, 16, 30), "off_peak", "shoulder"),
    (datetime(2026, 12, 2, 17, 0), "mid_peak", "winter"),
])
def test_dtg_off_outside_summer_peak_every_tick(now, period, season):
    strat, _ = _summer(now=now)
    strat._tick_dtg_desired = (True, 22, "export")   # last tick was ON
    strat.determine_mode(period, season, now=now)
    assert strat._tick_dtg_desired[0] is False


def test_dtg_off_sep30_to_oct1():
    strat, _ = _summer(now=datetime(2026, 9, 30, 17, 0))
    strat.determine_mode("peak", "summer", now=datetime(2026, 9, 30, 17, 0))
    assert strat._tick_dtg_desired[0] is True
    strat.determine_mode("off_peak", "shoulder", now=datetime(2026, 10, 1, 16, 30))
    assert strat._tick_dtg_desired[0] is False


def test_dtg_off_on_grid_disconnect_early_return():
    strat, hass = _summer()
    strat.determine_mode("peak", "summer", now=_JUL15_1700)
    assert strat._tick_dtg_desired[0] is True
    from ec_phalanx_entities import PHALANX_GRID_ENABLED_ENTITY
    hass.set_state(PHALANX_GRID_ENABLED_ENTITY, "off")
    strat.determine_mode("peak", "summer", now=_JUL15_1700)
    assert strat._tick_dtg_desired == (False, None, "no_decision")
    assert strat._tick_export_planned is False


def test_winter_inert_no_export_state():
    """Winter with every R3b switch ON: no plan, no desire, seam = R2."""
    strat, _ = _summer(now=datetime(2026, 12, 2, 17, 0))
    strat.determine_mode("mid_peak", "winter", now=datetime(2026, 12, 2, 17, 0))
    assert strat._tick_export_planned is False
    assert strat._tick_dtg_desired[0] is False


def test_peak_reserve_raised_when_reserve_governs(monkeypatch):
    """B0 knob DTG_LIMIT_GOVERNS_STOP False → peak reserve = stop 43
    (10 + ceil(6.0 x 2.0 / 36.878 x 100) = 10 + 33)."""
    strat, _ = _summer()
    res = strat.determine_mode("peak", "summer", now=_JUL15_1700)
    assert _reserve(res) in (None, 10)
    import importlib
    from custom_components.universal_room_automation.domain_coordinators.energy_battery import (
        BatteryStrategy,
    )
    # Patch the energy_const the strategy's package resolves at call time
    # (another file's purge can leave a different module object in ec_k).
    _live_k = importlib.import_module(
        BatteryStrategy.__module__.rsplit(".", 1)[0] + ".energy_const")
    monkeypatch.setattr(_live_k, "DTG_LIMIT_GOVERNS_STOP", False)
    monkeypatch.setattr(ec_k, "DTG_LIMIT_GOVERNS_STOP", False)
    strat2, _ = _summer()
    res2 = strat2.determine_mode("peak", "summer", now=_JUL15_1700)
    assert _reserve(res2) == 43


# ===========================================================================
# DtgReconciler
# ===========================================================================

_SW = "switch.dtg_arm"
_LIM = "number.dtg_limit"
_SEL = "select.dtg_type"
_SAVE = "button.dtg_save"
_DAYS = [f"switch.dtg_day_{i}" for i in range(7)]


class _RHass:
    def __init__(self, sw="off", land=True):
        self._st = {}
        self.calls = []
        self.land = land
        for e in [_SW, *_DAYS]:
            self._st[e] = SimpleNamespace(state="off")
        self._st[_SW].state = sw
        for e in (_LIM, _SEL, _SAVE):
            self._st[e] = SimpleNamespace(state="0")
        self.states = SimpleNamespace(get=self._st.get)
        self.services = SimpleNamespace(async_call=self._call)

    async def _call(self, domain, service, data, blocking=False):
        self.calls.append((domain, service, dict(data)))
        eid = data["entity_id"]
        if self.land and domain == "switch":
            self._st[eid].state = "on" if service == "turn_on" else "off"
        if self.land and domain == "number":
            self._st[eid].state = str(data["value"])


def _rec(hass, cfg=None, notes=None):
    c = {
        ec_k.CONF_ENERGY_DTG_SWITCH_ENTITY: _SW,
        ec_k.CONF_ENERGY_DTG_LIMIT_ENTITY: _LIM,
        ec_k.CONF_ENERGY_DTG_SCHEDULE_TYPE_ENTITY: _SEL,
        ec_k.CONF_ENERGY_DTG_SAVE_ENTITY: _SAVE,
    }
    for k, e in zip(ec_k.CONF_ENERGY_DTG_DAY_SWITCH_ENTITIES, _DAYS):
        c[k] = e
    if cfg is not None:
        c = cfg
    notes = notes if notes is not None else []

    async def _n(t, m, s):
        notes.append((t, s))
    return DtgReconciler(hass, c, notify=_n), notes


@pytest.mark.asyncio
async def test_dtg_reconciler_no_write_when_state_matches():
    hass = _RHass(sw="off")
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (False, None, "x"),
                      observation_mode=False, in_summer_peak=True)
    assert hass.calls == []
    assert r.healthy(_DAY) is True


@pytest.mark.asyncio
async def test_dtg_limit_written_before_arm_and_weekday_only():
    """Wednesday (weekday 2): limit then day switch then save, then arm."""
    hass = _RHass(sw="off")
    hass._st[_DAYS[0]].state = "on"   # Monday left on from an earlier arm
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "export"),
                      observation_mode=False, in_summer_peak=True)
    assert hass.calls == [
        ("select", "select_option", {"entity_id": _SEL,
                                     "option": "Discharge To Grid Schedule"}),
        ("number", "set_value", {"entity_id": _LIM, "value": 22}),
        ("switch", "turn_off", {"entity_id": _DAYS[0]}),
        ("switch", "turn_on", {"entity_id": _DAYS[2]}),
        ("button", "press", {"entity_id": _SAVE}),
        ("switch", "turn_on", {"entity_id": _SW}),
    ]
    assert [hass._st[d].state for d in _DAYS] == [
        "off", "off", "on", "off", "off", "off", "off"]


@pytest.mark.asyncio
async def test_dtg_limit_rewrite_deadband():
    """Fix-up D-LOW-1: a limit below the stop is never accepted (22 → 23
    rewrites); the deadband only suppresses a LOWER stop within 2 points
    (23 → 22: no write; 23 → 21: rewrite)."""
    hass = _RHass(sw="off")
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    hass.calls.clear()
    await r.reconcile(_JUL15_1700, (True, 23, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert ("number", "set_value", {"entity_id": _LIM, "value": 23}) in hass.calls
    hass.calls.clear()
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert hass.calls == []
    await r.reconcile(_JUL15_1700, (True, 21, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert ("number", "set_value", {"entity_id": _LIM, "value": 21}) in hass.calls


@pytest.mark.asyncio
async def test_dtg_limit_rewritten_when_live_limit_below_stop():
    """Fix-up D-MED-4: the in-memory last write says 22, but the LIVE limit
    reads 15 (changed in the Enphase app) → rewrite 22."""
    hass = _RHass(sw="off")
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    hass._st[_LIM].state = "15"
    hass.calls.clear()
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert ("number", "set_value", {"entity_id": _LIM, "value": 22}) in hass.calls


class _FailHass(_RHass):
    def __init__(self, fail, **kw):
        super().__init__(**kw)
        self.fail = fail

    async def _call(self, domain, service, data, blocking=False):
        if (domain, service) == self.fail:
            self.calls.append((domain, service, dict(data)))
            raise RuntimeError("cloud")
        return await super()._call(domain, service, data, blocking)


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", [
    ("number", "set_value"), ("select", "select_option"), ("button", "press"),
])
async def test_dtg_no_arm_when_limit_or_schedule_write_fails(fail):
    """Fix-up D-MED-3: no ON write unless select + limit + save succeeded;
    the limit is not recorded, so the next tick retries it."""
    hass = _FailHass(fail, sw="off")
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert ("switch", "turn_on", {"entity_id": _SW}) not in hass.calls
    assert r._last_limit_written is None
    hass.fail = None
    hass.calls.clear()
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert ("number", "set_value", {"entity_id": _LIM, "value": 22}) in hass.calls
    assert hass.calls[-1] == ("switch", "turn_on", {"entity_id": _SW})


@pytest.mark.asyncio
@pytest.mark.parametrize("obs,peak,desire,expect_on", [
    (False, True, True, True),
    (True, True, True, False),     # observation mode
    (False, False, True, False),   # outside the summer peak at reconcile time
    (False, True, False, False),   # tick desire OFF
])
async def test_dtg_want_on_conjuncts(obs, peak, desire, expect_on):
    """Fix-up D-MED-1: ON = desire AND in_summer_peak AND not observation."""
    hass = _RHass(sw="off")
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (desire, 22, "e"), observation_mode=obs,
                      in_summer_peak=peak)
    assert (("switch", "turn_on", {"entity_id": _SW}) in hass.calls) is expect_on


@pytest.mark.asyncio
async def test_dtg_limit_rounded_up_to_entity_step():
    """REV 5: entity step 5 → stop 22 written as 25 (rounded UP, never
    below the stop); stop 25 stays 25."""
    hass = _RHass(sw="off")
    hass._st[_LIM] = SimpleNamespace(state="0", attributes={"step": 5})
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "export"),
                      observation_mode=False, in_summer_peak=True)
    assert ("number", "set_value", {"entity_id": _LIM, "value": 25}) in hass.calls
    hass2 = _RHass(sw="off")
    hass2._st[_LIM] = SimpleNamespace(state="0", attributes={"step": 5})
    r2, _ = _rec(hass2)
    await r2.reconcile(_JUL15_1700, (True, 25, "export"),
                       observation_mode=False, in_summer_peak=True)
    assert ("number", "set_value", {"entity_id": _LIM, "value": 25}) in hass2.calls


@pytest.mark.asyncio
async def test_dtg_limit_step_fallback_when_entity_has_none(monkeypatch):
    """No `step` attribute → DTG_LIMIT_STEP_PCT_FALLBACK (patched to 4):
    stop 22 → 24."""
    # Patch the energy_const object the reconciler module actually bound
    # (another file's purge can leave a different object under the name).
    _dk = DtgReconciler._limit_step.__globals__["_k"]
    monkeypatch.setattr(_dk, "DTG_LIMIT_STEP_PCT_FALLBACK", 4)
    hass = _RHass(sw="off")
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "export"),
                      observation_mode=False, in_summer_peak=True)
    assert ("number", "set_value", {"entity_id": _LIM, "value": 24}) in hass.calls


@pytest.mark.asyncio
async def test_dtg_off_in_observation_mode():
    hass = _RHass(sw="on")
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "export"),
                      observation_mode=True, in_summer_peak=True)
    assert hass.calls == [("switch", "turn_off", {"entity_id": _SW})]


@pytest.mark.asyncio
async def test_dtg_armed_outside_window_turned_off_and_alerted_once():
    hass = _RHass(sw="on", land=False)
    r, notes = _rec(hass)
    t = datetime(2026, 10, 1, 16, 30)
    await r.reconcile(t, (False, None, "x"), observation_mode=False,
                      in_summer_peak=False)
    await r.reconcile(t, (False, None, "x"), observation_mode=False,
                      in_summer_peak=False)
    assert hass.calls == [("switch", "turn_off", {"entity_id": _SW})] * 2
    assert notes == [("Battery export schedule armed outside peak", "high")]


@pytest.mark.asyncio
async def test_dtg_unhealthy_after_three_mismatches_latched_for_day():
    hass = _RHass(sw="off", land=False)
    r, notes = _rec(hass)
    for _ in range(2):
        await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                          in_summer_peak=True)
    assert notes == []
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert notes == [("Battery export schedule not responding", "low")]
    # desired OFF now matches the observed OFF, but the day stays unhealthy.
    await r.reconcile(_JUL15_1700, (False, None, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert r.healthy(_DAY) is False
    assert r.healthy(date(2026, 7, 16)) is True


@pytest.mark.asyncio
async def test_dtg_off_on_unload():
    hass = _RHass(sw="on")
    r, _ = _rec(hass)
    await r.async_disarm()
    assert hass.calls == [("switch", "turn_off", {"entity_id": _SW})]
    hass.calls.clear()
    await r.async_disarm()     # already off → no write
    assert hass.calls == []


@pytest.mark.asyncio
async def test_dtg_unconfigured_inert():
    hass = _RHass(sw="on")
    r, _ = _rec(hass, cfg={})
    assert r.configured is False
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    await r.async_disarm()
    assert hass.calls == []
    assert r.healthy(_DAY) is False


# ===========================================================================
# EnergyCoordinator wiring (call-site anchors). The two body-driven
# anchors (shortfall NM drain, DTG capture) live in test_ec_outage_ledger.py
# beside the b2a trip-wire anchor (they need its module fixture).
# ===========================================================================


def _cycle_shell(body):
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._enabled = True
    c._ec_stopping = False
    c._cycle_in_flight = False
    c._push_bill_forecast_inputs = lambda: None
    c._maybe_schedule_utility_refresh = lambda: None
    c._maybe_schedule_forecast_refresh = lambda: None
    c._tou_boundary_unsub = object()
    c._decision_cycle_body = body
    seen = []

    async def _rt():
        seen.append(c._dtg_tick_capture)
    c._dtg_reconcile_tick = _rt
    return c, seen


@pytest.mark.asyncio
async def test_cycle_reconciles_on_every_exit_path():
    """Body raises before its capture → the finally reconciles OFF."""
    async def _boom():
        raise RuntimeError("x")
    c, seen = _cycle_shell(_boom)
    c._dtg_tick_capture = (True, 22, "export")   # stale prior tick
    with pytest.raises(RuntimeError):
        await c._async_decision_cycle()
    assert seen == [(False, None, "no_decision")]

    holder = []

    async def _ok():
        holder[0]._dtg_tick_capture = (True, 30, "export")
    c2, seen2 = _cycle_shell(_ok)
    holder.append(c2)
    await c2._async_decision_cycle()
    assert seen2 == [(True, 30, "export")]


@pytest.mark.asyncio
async def test_reconcile_tick_drives_reconciler_and_pushes_health():
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    from custom_components.universal_room_automation.domain_coordinators.energy_tou import (
        TOURateEngine,
    )
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._tou = TOURateEngine()
    c._observation_mode = True
    c._battery = SimpleNamespace(_dtg_configured=False, _dtg_leg_healthy=False)
    c._dtg_tick_capture = (True, 22, "export")
    dtg = SimpleNamespace(configured=True, healthy=lambda d: True,
                          reconcile=AsyncMock())
    c._dtg = dtg
    await c._dtg_reconcile_tick()
    args, kw = dtg.reconcile.call_args
    assert args[1] == (True, 22, "export")
    assert kw["observation_mode"] is True
    assert (c._battery._dtg_configured, c._battery._dtg_leg_healthy) == (True, True)


@pytest.mark.asyncio
async def test_teardown_disarms_dtg():
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._stop_save_unsub = None
    c._cancel_actuation_timers = lambda: None
    c._stop_persist_done = True
    disarm = AsyncMock()
    c._dtg = SimpleNamespace(async_disarm=disarm)

    class _Stop(Exception):
        pass

    def _halt():
        raise _Stop()
    # Stop right after the disarm (the next statement reads this attr).
    type(c).__dict__  # noqa: B018
    c.__dict__["_optimizer_intent_unsub"] = None
    try:
        await c.async_teardown()
    except Exception:  # noqa: BLE001 — later teardown steps need more stubs
        pass
    disarm.assert_awaited_once()


@pytest.mark.asyncio
async def test_peak_export_forecast_producer(monkeypatch):
    """Summer + export ON: one 1-hour window per peak hour, pushed as
    hourly; winter: no DB read at all."""
    from custom_components.universal_room_automation.domain_coordinators import (
        energy_forecast_tomorrow as eft,
    )
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator, _DOMAIN,
    )
    strat, _ = _make()
    strat._peak_export_enabled = True
    calls = []

    def _fake(rows, *, start_hour, end_hour, **kw):
        calls.append((start_hour, end_hour))
        return (1.5, 14)
    monkeypatch.setattr(eft, "window_net_load_forecast", _fake)
    db = SimpleNamespace(get_energy_history_window_rows=AsyncMock(return_value=[]))
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._battery = strat
    c.hass = SimpleNamespace(data={_DOMAIN: {"database": db}})
    await c._refresh_peak_export_forecast(datetime(2026, 7, 15, 9, 0))
    assert calls == [(16, 17), (17, 18), (18, 19), (19, 20)]
    assert strat._peak_export_forecast["hourly"] == {16: 1.5, 17: 1.5, 18: 1.5, 19: 1.5}
    db.get_energy_history_window_rows.reset_mock()
    strat._peak_export_forecast = None
    await c._refresh_peak_export_forecast(datetime(2026, 12, 2, 9, 0))
    db.get_energy_history_window_rows.assert_not_called()
    assert strat._peak_export_forecast is None


@pytest.mark.asyncio
async def test_forecast_tick_calls_peak_export_producer():
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    for name in ("_set_predictor_shadow_temp", "_async_refresh_tomorrow_forecast",
                 "_refresh_buffer_need_forecast"):
        setattr(c, name, AsyncMock())
    c._refresh_peak_export_forecast = AsyncMock()
    await c._forecast_tick(_JUL15_0900)
    c._refresh_peak_export_forecast.assert_awaited_once_with(_JUL15_0900)


def test_r3b_defaults_and_kill_switch_route():
    """Parsimony ruling: only the enable is an entity; the rest are rung-1
    constants seeded on the strategy (D-2 floor 20, margin 2.0 (REV 6), summer fill 100, wear 0)."""
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    fresh, _ = _make()
    assert (fresh._peak_export_enabled, fresh._peak_export_floor,
            fresh._export_need_margin, fresh._summer_buffer_target,
            fresh._wear_cost_cents) == (False, 20, 2.0, 100, 0.0)
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = fresh
    ec.peak_export_enabled = True
    assert fresh._peak_export_enabled is True and ec.peak_export_enabled is True


# ===========================================================================
# Battery round-trip efficiency: ONE accessor, rung-3 Number
# ===========================================================================


@pytest.mark.parametrize("value,expect", [
    (0.80, 0.80), (0.5, 0.70), (1.5, 0.98), ("junk", 0.85), (None, 0.85),
    (float("nan"), 0.85),
])
def test_set_battery_rte_clamps(value, expect):
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    strat, _ = _make()
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = strat
    ec.set_battery_rte(value)
    assert strat.round_trip_efficiency == pytest.approx(expect)


def test_rte_setting_drives_need():
    """RTE 0.81 (sqrt 0.9) → 10 + 1.4*8/(0.9*40)*100 = 10 + 31.11 = 41.11
    → 42 (vs 41 at 0.85): the need reads the per-home setting."""
    strat, _ = _make()
    strat._rte = 0.81
    _push(strat, datetime(2026, 12, 1, 21, 0))
    assert strat.effective_peak_buffer_target(datetime(2026, 12, 1, 21, 0)) == 42


@pytest.mark.parametrize("wear,expect", [(1.9, True), (2.0, False)])
def test_export_wear_gate_reads_export_rate(wear, expect):
    """Credit cut to 75 % of import: export peak 0.75 x 16.1843 = 12.1382 c;
    spread 12.1382 - 10.2018 = 1.9364 c/kWh. Import rate unchanged, so a
    gate reading the import rate (spread 5.98) would pass wear 2.0."""
    strat, _ = _summer(now=_JUL15_0900)
    real = strat._tou.get_export_rate
    strat._tou.get_export_rate = lambda t=None: 0.75 * real(t)
    strat._wear_cost_cents = wear
    assert strat._export_wear_gate_ok(_JUL15_1700) is expect


def test_rte_setting_drives_stop_level_and_wear_gate():
    """RTE 0.75 (sqrt 0.866025): stop = 10 + ceil(6.0 x 2.0 / (0.866025 x
    40) x 100) = 10 + ceil(34.64) = 45 (vs 43 at 0.85). RTE 0.81 wear
    spread = 16.1843 - 8.6715/0.81 = 16.1843 - 10.7056 = 5.4787 → wear 5.6
    blocks (at 0.85 it passes, spread 5.98)."""
    strat, _ = _summer()
    strat._rte = 0.75
    assert strat.export_stop_level(_JUL15_1700) == (45, "ok")
    strat._rte = 0.81
    strat._wear_cost_cents = 5.6
    assert strat._export_wear_gate_ok(_JUL15_1700) is False
    strat._rte = 0.85
    assert strat._export_wear_gate_ok(_JUL15_1700) is True


@pytest.mark.asyncio
async def test_rte_setting_drives_window_producer(monkeypatch):
    """Both producer calls pass the per-home RTE, not the constant."""
    from custom_components.universal_room_automation.domain_coordinators import (
        energy_forecast_tomorrow as eft,
    )
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator, _DOMAIN,
    )
    seen = []

    def _fake(rows, **kw):
        seen.append(kw["rte"])
        return (1.0, 14)
    monkeypatch.setattr(eft, "window_net_load_forecast", _fake)
    strat, _ = _make()
    strat._rte = 0.77
    strat._peak_export_enabled = True
    db = SimpleNamespace(get_energy_history_window_rows=AsyncMock(return_value=[]))
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._battery = strat
    c.hass = SimpleNamespace(data={_DOMAIN: {"database": db}})
    await c._refresh_buffer_need_forecast(datetime(2026, 12, 1, 21, 0))
    await c._refresh_peak_export_forecast(datetime(2026, 7, 15, 9, 0))
    assert seen and set(seen) == {0.77}


def test_rte_read_only_via_accessor():
    """AST lint: outside the allowlist, no code reads ARBITRAGE_RTE (the
    fallback default) — every consumer goes through
    `BatteryStrategy.round_trip_efficiency`."""
    import ast
    from pathlib import Path
    base = (Path(__file__).resolve().parents[2] / "custom_components"
            / "universal_room_automation")
    allow = {
        "domain_coordinators/energy_battery.py": {"__init__", "round_trip_efficiency"},
        "domain_coordinators/energy.py": {"set_battery_rte", "_ARBITRAGE_RTE"},
        "number.py": {"BatteryRoundTripEfficiencyNumber"},
        "domain_coordinators/energy_const.py": {"<module>"},
    }
    bad = []
    for path in base.rglob("*.py"):
        rel = path.relative_to(base).as_posix()
        tree = ast.parse(path.read_text())

        def walk(node, scope):
            for child in ast.iter_child_nodes(node):
                sc = scope
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    sc = child.name
                if isinstance(child, ast.Name) and child.id == "ARBITRAGE_RTE":
                    if sc not in allow.get(rel, set()):
                        bad.append((rel, sc, child.lineno))
                if (isinstance(child, ast.Attribute) and child.attr == "ARBITRAGE_RTE"
                        and sc not in allow.get(rel, set())):
                    bad.append((rel, sc, child.lineno))
                walk(child, sc)
        walk(tree, "<module>")
    assert bad == []


# ===========================================================================
# Monthly RTE measure-and-warn
# ===========================================================================

from custom_components.universal_room_automation.domain_coordinators import (  # noqa: E402
    energy_rte_measure as rm,
)

_T0 = 1_780_000_000.0


def _fixture_rows(hours=24 * 21, *, glitch_at=None, idle=0.1):
    """Synthetic 21 days, a repeating 24-h pattern (kWh per hour):
    12 charge hours of 2.0, 6 discharge hours of 3.0, 6 idle hours charging
    0.1 (standby). Per day: C = 24 + 0.6 = 24.6, D = 18.0, idle C 0.1.
    standby s = median idle = 0.1/h → RTE = 18*21 / (24.6*21 - 0.1*504)
    = 378 / (516.6 - 50.4) = 378 / 466.2 = 0.8108 → 0.811."""
    c_rows, d_rows = [], []
    c = d = 0.0
    c_rows.append({"start": _T0, "sum": c})
    d_rows.append({"start": _T0, "sum": d})
    for h in range(1, hours + 1):
        k = (h - 1) % 24
        if k < 12:
            c += 2.0
        elif k < 18:
            d += 3.0
        else:
            c += idle
        if glitch_at is not None and h == glitch_at:
            c_rows.append({"start": _T0 + 3600 * h, "sum": c + 2000.0})
        else:
            c_rows.append({"start": _T0 + 3600 * h, "sum": c})
        d_rows.append({"start": _T0 + 3600 * h, "sum": d})
    return c_rows, d_rows


def test_measure_rte_hand_derived():
    c, d = _fixture_rows()
    assert rm.measure_rte(c, d) == (0.811, 21.0)


def test_measure_rte_drops_glitch_hours():
    """A +2000 kWh transient at hour 50 (recovering next hour): both its
    pairs are dropped (one positive over the bound, one negative) → 2
    charge hours lost (2 x 2.0 kWh... hour 50 is k=1, a 2.0 charge hour,
    and hour 51 k=2 also 2.0): C = 516.6 - 4.0 = 512.6, hours 502 →
    378 / (512.6 - 50.2) = 378/462.4 = 0.8175 → 0.817."""
    c, d = _fixture_rows(glitch_at=50)
    rte, days = rm.measure_rte(c, d)
    assert rte == pytest.approx(0.817, abs=0.0005)


def test_measure_rte_fail_closed_short_window():
    c, d = _fixture_rows(hours=24 * 19)   # 19 days < 20
    assert rm.measure_rte(c, d)[0] is None


def test_measure_rte_fail_closed_no_standby_hours():
    """Idle hours charging 0.5 kWh are not standby-class (>= 0.3) → no
    standby hours → None."""
    c, d = _fixture_rows(idle=0.5)
    assert rm.measure_rte(c, d)[0] is None


class _RegEnt(SimpleNamespace):
    pass


def _reg(entries):
    return SimpleNamespace(
        entities={e.entity_id: e for e in entries},
        async_get=lambda eid: next((e for e in entries if e.entity_id == eid), None),
    )


def _ent(eid, key, dev, platform="enphase_envoy", disabled=None):
    return _RegEnt(entity_id=eid, translation_key=key, device_id=dev,
                   platform=platform, disabled_by=disabled)


def test_resolve_counters_prefers_soc_device(monkeypatch):
    from homeassistant.helpers import entity_registry as er
    ents = [
        _ent("sensor.soc", None, "devA"),
        _ent("sensor.a_c", "lifetime_battery_charged", "devA"),
        _ent("sensor.a_d", "lifetime_battery_discharged", "devA"),
        _ent("sensor.b_c", "lifetime_battery_charged", "devB"),
        _ent("sensor.b_d", "lifetime_battery_discharged", "devB"),
        _ent("sensor.x_c", "lifetime_battery_charged", "devA", platform="other"),
    ]
    monkeypatch.setattr(er, "async_get", lambda hass: _reg(ents))
    assert rm.resolve_counter_entities(None, "sensor.soc") == ("sensor.a_c", "sensor.a_d")
    # Ambiguous without the SOC device → None (fail closed).
    assert rm.resolve_counter_entities(None, None) is None


class _MHass:
    def __init__(self):
        self.config = SimpleNamespace(components={"recorder"})
        self.tasks = []

    def async_create_task(self, coro):
        import asyncio
        t = asyncio.ensure_future(coro)
        self.tasks.append(t)
        return t


def _measurer(monkeypatch, setting=0.85, rows=None, created=None):
    strat, _ = _make()
    strat._rte = setting
    notes = []

    async def _n(t, m, s):
        notes.append((t, s))
    m = rm.RteMeasurer(_MHass(), strat, _n, "sensor.soc",
                       created or datetime(2026, 12, 1, 0, 0))
    monkeypatch.setattr(rm, "resolve_counter_entities", lambda h, s: ("c", "d"))
    c, d = rows or _fixture_rows()

    async def _q(start, ids):
        return {"c": c, "d": d}
    m._query = _q

    async def _load():
        m._loaded = True
    m._load = _load
    return m, strat, notes


@pytest.mark.asyncio
async def test_measurer_warns_once_per_month_when_off_by_more_than_003(monkeypatch):
    """Measured 0.811 vs setting 0.85: |diff| 0.039 > 0.03 → one notice."""
    m, strat, notes = _measurer(monkeypatch)
    now = datetime(2026, 12, 2, 0, 0)
    await m.async_run(now)
    st = strat._rte_measured   # shown on "Battery Efficiency Measured"
    assert st["battery_rte_measured"] == 0.811
    assert st["battery_rte_measured_days"] == 21.0
    assert st["battery_rte_measured_at"] == now.isoformat()
    assert notes == [("Battery round-trip efficiency differs from the setting", "low")]
    # Not due again inside 30 days; and the month's notice is spent.
    m._last_success = None
    m._last_attempt = None
    await m.async_run(datetime(2026, 12, 20, 0, 0))
    assert len(notes) == 1
    assert strat.round_trip_efficiency == 0.85   # never auto-set


@pytest.mark.parametrize("setting,warn", [(0.84, False), (0.78, True), (0.782, False)])
@pytest.mark.asyncio
async def test_measurer_warn_delta_boundary(monkeypatch, setting, warn):
    """0.811 vs 0.84 → 0.029 no; vs 0.78 → 0.031 yes; vs 0.782 → 0.029 no."""
    m, _, notes = _measurer(monkeypatch, setting=setting)
    await m.async_run(datetime(2026, 12, 2, 0, 0))
    assert bool(notes) is warn


@pytest.mark.asyncio
async def test_measurer_fail_closed_insufficient(monkeypatch):
    m, strat, notes = _measurer(monkeypatch, setting=0.5,
                                rows=_fixture_rows(hours=24 * 10))
    await m.async_run(datetime(2026, 12, 2, 0, 0))
    assert strat._rte_measured["battery_rte_measured"] is None
    assert notes == []


def test_measurer_schedule_gates(monkeypatch):
    """Startup delay 900 s; single flight; interval."""
    m, _, _ = _measurer(monkeypatch, created=datetime(2026, 12, 2, 0, 0))
    m._loaded = True
    calls = []
    m.async_run = lambda now: calls.append(now) or _noop()
    m.hass.async_create_task = lambda coro: SimpleNamespace(done=lambda: True)
    m.maybe_schedule(datetime(2026, 12, 2, 0, 14, 59))
    assert calls == []
    m.maybe_schedule(datetime(2026, 12, 2, 0, 15, 0))
    assert len(calls) == 1
    m._last_success = datetime(2026, 12, 2, 0, 15)
    m.maybe_schedule(datetime(2026, 12, 31, 0, 0))
    assert len(calls) == 1
    m.maybe_schedule(datetime(2027, 1, 1, 0, 16))
    assert len(calls) == 2


async def _noop():
    return None


@pytest.mark.asyncio
async def test_cycle_schedules_rte_measurer():
    """Call-site anchor: the cycle's finally schedules the measurer."""
    async def _ok():
        return None
    c, _ = _cycle_shell(_ok)
    seen = []
    c._rte_measurer = SimpleNamespace(maybe_schedule=lambda now: seen.append(now))
    await c._async_decision_cycle()
    assert len(seen) == 1



# ===========================================================================
# REV 4 A: winter evening window sized too
# ===========================================================================


def test_evening_window_sized_at_shipped_constants():
    """Dec 2 10:00 → 17:00 window, 14 kWh: 10 + 1.4*14/36.878*100 = 10 +
    53.15 = 63.15 → 64 (cap 90)."""
    strat, _ = _make()
    now = datetime(2026, 12, 2, 10, 0)
    _push(strat, now, kwh=14.0, key=("winter", 17, 21))
    assert strat.effective_peak_buffer_target(now) == 64


def test_shortfall_covers_evening_window():
    """Same trip-wire on the 17-21 window: 17:30 seeds, 18:00 +2 kW x 600 s
    = 0.33 kWh; closes at 21:00."""
    strat, hass = _make()
    hass.set_state(_BPW, "0", attributes={"unit_of_measurement": "W"})
    t10 = datetime(2026, 12, 2, 10, 0)
    _push(strat, t10, key=("winter", 17, 21))
    strat.determine_mode("off_peak", "winter", now=t10)
    strat.determine_mode("mid_peak", "winter", now=datetime(2026, 12, 2, 17, 0))
    hass.set_state(_NET, "2000", attributes={"unit_of_measurement": "W"})
    hass.set_state("sensor.test_b1_battery_soc", "10")
    for t in (datetime(2026, 12, 2, 17, 30), datetime(2026, 12, 2, 18, 0)):
        strat.determine_mode("mid_peak", "winter", now=t)
    strat.determine_mode("off_peak", "winter", now=datetime(2026, 12, 2, 21, 0))
    assert strat._r2_last_shortfall["window_start"] == "2026-12-02T17:00:00"
    assert strat._r2_last_shortfall["shortfall_kwh"] == pytest.approx(0.33)


# ===========================================================================
# REV 4 B: R1 + R2 one switch, with migration
# ===========================================================================


class _RestoreData2026_11:
    """HA 2026.11 RestoreStateData shape (RESTORE-STATE-HA2026-11-COMPAT-1):
    NO `last_states`; `last_states_by_entity_id`,
    `last_states_by_entity_registry_id` and `async_get_stored_state`.
    `reg_ids` is the SAME live dict the fake entity registry mutates on
    `async_remove`, so resolution order vs removal is observable."""

    def __init__(self, by_reg_id, reg_ids):
        self.last_states_by_entity_id = {}
        self.last_states_by_entity_registry_id = by_reg_id
        self._reg_ids = reg_ids

    def async_get_stored_state(self, entity_id):
        rid = self._reg_ids.get(entity_id)
        if rid is not None:
            return self.last_states_by_entity_registry_id.get(rid)
        return self.last_states_by_entity_id.get(entity_id)


def _merge_env(monkeypatch, old_state, new_state="on", old_exists=True,
               new_exists=True, hass=None, shape="ha_2026_11"):
    from homeassistant.core import State
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers import restore_state as rs
    from custom_components.universal_room_automation import switch as sw
    removed = []
    ids = {sw.R2_MERGED_SWITCH_UNIQUE_ID: "switch.ura_smart_battery_fill"}
    if not new_exists:
        ids = {}
    if old_exists:
        ids[sw.R1_PRESERVE_SWITCH_UNIQUE_ID] = "switch.ura_keep_charge"
    # entity_id -> registry id for every REGISTERED entity. `async_remove`
    # drops the entry, so (like real HA 2026.11) a stored-state lookup after
    # removal cannot resolve the registry id and falls back to
    # `last_states_by_entity_id`, which here does not hold R1's state.
    reg_ids = {eid: f"rid-{eid}" for eid in ids.values()}

    def _async_remove(entity_id):
        removed.append(entity_id)
        reg_ids.pop(entity_id, None)

    reg = SimpleNamespace(
        async_get_entity_id=lambda d, p, uid: ids.get(uid),
        async_remove=_async_remove,
    )
    last = {}
    if old_state is not None:
        last["switch.ura_keep_charge"] = rs.StoredState(
            State("switch.ura_keep_charge", old_state), None, datetime(2026, 12, 1))
    last["switch.ura_smart_battery_fill"] = rs.StoredState(
        State("switch.ura_smart_battery_fill", new_state, {"friendly_name": "x"}),
        None, datetime(2026, 12, 1))
    if shape == "legacy":
        data = SimpleNamespace(last_states=last)
    else:
        data = _RestoreData2026_11(
            {f"rid-{e}": st for e, st in last.items()}, reg_ids)
        assert not hasattr(data, "last_states")
    if hass is None:
        hass = SimpleNamespace(data={})
    monkeypatch.setattr(er, "async_get", lambda hass: reg)
    monkeypatch.setattr(rs, "async_get", lambda hass: data)
    sw.migrate_r1_r2_switch_merge(hass)
    return hass, removed


def _merged_switch(monkeypatch, hass, own_state):
    """Drive the merged switch's real `async_added_to_hass` with its own
    saved state `own_state` (None = no saved state). Returns the fake EC."""
    from custom_components.universal_room_automation import switch as sw
    from custom_components.universal_room_automation.const import DOMAIN
    from homeassistant.core import State
    notified = []
    energy = SimpleNamespace(
        buffer_need_enabled=True,
        register_sub_switch_for_restore_accounting=lambda s: None,
        notify_sub_switch_restore_complete=lambda: notified.append(1),
        notified=notified,
    )
    hass.data.setdefault(DOMAIN, {})["coordinator_manager"] = SimpleNamespace(
        coordinators={"energy": energy})
    ent = sw.ECBufferNeedSwitch(hass, SimpleNamespace(data={}, options={}))
    ent.hass = hass

    async def _last():
        return None if own_state is None else State(
            "switch.ura_smart_battery_fill", own_state)

    async def _noop(self):
        return None
    monkeypatch.setattr(ent, "async_get_last_state", _last)
    monkeypatch.setattr(ent, "async_on_remove", lambda f: None)
    monkeypatch.setattr(ent, "async_write_ha_state", lambda: None)
    import homeassistant.helpers.dispatcher as disp
    monkeypatch.setattr(disp, "async_dispatcher_connect", lambda *a, **k: (lambda: None))
    monkeypatch.setattr(sw.RestoreEntity, "async_added_to_hass", _noop, raising=False)
    return ent, energy


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", ["ha_2026_11", "legacy"])
@pytest.mark.parametrize("old,new,expect", [
    ("off", "on", False),    # either off → off, even over the merged ON
    ("on", "on", True),
    ("on", "off", False),
    ("off", "off", False),
])
async def test_switch_merge_migration_either_off_is_off(
    monkeypatch, shape, old, new, expect,
):
    hass, removed = _merge_env(monkeypatch, old, new, shape=shape)
    assert removed == ["switch.ura_keep_charge"]     # registry entry removed
    ent, energy = _merged_switch(monkeypatch, hass, new)
    await ent.async_added_to_hass()
    assert energy.buffer_need_enabled is expect
    assert energy.notified == [1]                    # restore accounted once


@pytest.mark.parametrize("shape", ["ha_2026_11", "legacy"])
@pytest.mark.parametrize("old,flag", [("off", True), ("on", False)])
def test_switch_merge_sets_force_off_flag_only_when_r1_off(
    monkeypatch, shape, old, flag,
):
    from custom_components.universal_room_automation import switch as sw
    from custom_components.universal_room_automation.const import DOMAIN
    hass, removed = _merge_env(monkeypatch, old, "on", shape=shape)
    assert hass.data.get(DOMAIN, {}).get(sw.R1R2_MERGE_FORCE_OFF_KEY, False) is flag
    assert removed == ["switch.ura_keep_charge"]


def test_switch_merge_migration_idempotent_when_already_gone(monkeypatch):
    from custom_components.universal_room_automation import switch as sw
    from custom_components.universal_room_automation.const import DOMAIN
    hass, removed = _merge_env(monkeypatch, None, "on", old_exists=False)
    assert removed == []
    assert sw.R1R2_MERGE_FORCE_OFF_KEY not in hass.data.get(DOMAIN, {})


@pytest.mark.asyncio
@pytest.mark.parametrize("own", ["unavailable", "unknown"])
async def test_merged_switch_bug52_skip_kept_without_flag(monkeypatch, own):
    """No R1-off flag + a poisoned own restore → the Bug Class #52 skip
    keeps the seeded value (True) and still accounts the restore."""
    hass = SimpleNamespace(data={})
    ent, energy = _merged_switch(monkeypatch, hass, own)
    await ent.async_added_to_hass()
    assert energy.buffer_need_enabled is True
    assert energy.notified == [1]


@pytest.mark.asyncio
async def test_merged_switch_force_off_deferred_until_ec_ready(monkeypatch):
    """Review B M1: R1 saved OFF, merged switch saved ON, EC not up at add
    time -> the OFF is deferred; `_handle_ec_ready` lands it once, and a
    second ready signal or a retry-timer fire neither re-applies nor
    re-notifies."""
    from custom_components.universal_room_automation import switch as sw
    from custom_components.universal_room_automation.const import DOMAIN
    hass, removed = _merge_env(monkeypatch, "off", "on")
    assert removed == ["switch.ura_keep_charge"]
    ent, energy = _merged_switch(monkeypatch, hass, "on")
    timers = []
    monkeypatch.setattr(sw, "async_call_later",
                        lambda h, d, cb: timers.append(cb) or (lambda: None))
    manager = hass.data[DOMAIN].pop("coordinator_manager")  # EC not up yet
    await ent.async_added_to_hass()
    assert energy.buffer_need_enabled is True     # nothing applied yet
    assert energy.notified == []
    assert len(timers) == 1                       # retry chain armed
    hass.data[DOMAIN]["coordinator_manager"] = manager
    ent._handle_ec_ready()
    assert energy.buffer_need_enabled is False
    assert energy.notified == [1]
    energy.buffer_need_enabled = True             # detect any re-apply
    ent._handle_ec_ready()
    timers[0]()
    assert energy.buffer_need_enabled is True
    assert energy.notified == [1]


@pytest.mark.asyncio
async def test_merged_switch_flag_wins_over_poisoned_own_state(monkeypatch):
    from custom_components.universal_room_automation import switch as sw
    from custom_components.universal_room_automation.const import DOMAIN
    hass = SimpleNamespace(data={DOMAIN: {sw.R1R2_MERGE_FORCE_OFF_KEY: True}})
    ent, energy = _merged_switch(monkeypatch, hass, "unavailable")
    await ent.async_added_to_hass()
    assert energy.buffer_need_enabled is False
    assert sw.R1R2_MERGE_FORCE_OFF_KEY not in hass.data[DOMAIN]  # popped


def test_merged_switch_drives_both_flags():
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    strat, _ = _make()
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = strat
    ec.buffer_need_enabled = False
    assert (strat._buffer_need_enabled, strat._prepeak_preserve_enabled) == (False, False)
    ec.buffer_need_enabled = True
    assert (strat._buffer_need_enabled, strat._prepeak_preserve_enabled) == (True, True)


def test_final_entity_labels():
    from custom_components.universal_room_automation import number as nm
    from custom_components.universal_room_automation import switch as sw
    assert sw.ECBufferNeedSwitch(None, None)._attr_name == "Smart Battery Fill"
    assert sw.ECPeakExportSwitch(None, None)._attr_name == "Summer Peak Export"
    _e = SimpleNamespace(data={}, options={})
    assert nm.BatteryRoundTripEfficiencyNumber(None, _e).name == "Battery Efficiency"
    assert not hasattr(sw, "ECPrepeakPreserveSwitch")


# ===========================================================================
# REV 4 D: Battery Efficiency Measured sensor
# ===========================================================================


@pytest.mark.parametrize("measured,setting,status", [
    (0.85, 0.85, "ok"), (0.87, 0.85, "ok"),        # 0.02 not > 0.02
    (0.871, 0.85, "watch"), (0.88, 0.85, "watch"),  # 0.03 not > 0.03
    (0.881, 0.85, "drifted"), (0.81, 0.85, "drifted"),
    (None, 0.85, None),
])
def test_rte_status_bands(measured, setting, status):
    assert rm.rte_status(measured, setting) == status


def test_measured_sensor_state_attrs_and_icon():
    from custom_components.universal_room_automation import sensor as sn
    strat, _ = _make()
    strat._rte_measured = {"battery_rte_measured": 0.811,
                           "battery_rte_measured_at": "2026-12-02T00:00:00",
                           "battery_rte_measured_days": 21.0}
    ent = sn.EnergyBatteryEfficiencyMeasuredSensor.__new__(
        sn.EnergyBatteryEfficiencyMeasuredSensor)
    ent.hass = SimpleNamespace(data={"universal_room_automation": {
        "coordinator_manager": SimpleNamespace(
            coordinators={"energy": SimpleNamespace(_battery=strat)})}})
    assert ent.native_value == 0.811
    assert ent.extra_state_attributes == {
        "setting": 0.85, "drift": -0.039, "measured_days": 21.0,
        "measured_at": "2026-12-02T00:00:00", "status": "drifted",
    }
    assert ent.icon == "mdi:battery-alert"
    strat._rte = 0.82
    assert ent.extra_state_attributes["status"] == "ok"
    assert ent.icon == "mdi:battery-check"
    assert sn.EnergyBatteryEfficiencyMeasuredSensor._attr_entity_category is not None


# ===========================================================================
# REV 4 B migration call-site anchors (platform setup)
# ===========================================================================


def _cm_entry():
    from custom_components.universal_room_automation.const import (
        CONF_ENTRY_TYPE, ENTRY_TYPE_COORDINATOR_MANAGER,
    )
    return SimpleNamespace(
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_COORDINATOR_MANAGER}, options={},
        entry_id="cm", async_on_unload=lambda *a: None,
        add_update_listener=lambda *a: None,
    )


@pytest.mark.asyncio
async def test_switch_setup_runs_merge_migration(monkeypatch):
    from unittest.mock import MagicMock
    from custom_components.universal_room_automation import switch as sw
    calls = []
    monkeypatch.setattr(sw, "migrate_r1_r2_switch_merge", lambda h: calls.append(h))
    monkeypatch.setattr(sw, "_migrate_excess_solar_entity_id", lambda h, e: None)
    monkeypatch.setattr(sw, "_cleanup_solar_banking_orphan", lambda h: None)
    hass = MagicMock()
    hass.data = {}
    added = []
    try:
        await sw.async_setup_entry(hass, _cm_entry(), lambda ents, *a, **k: added.extend(ents))
    except Exception:  # noqa: BLE001 — later constructors may need more stubs
        pass
    assert calls == [hass]


@pytest.mark.asyncio
async def test_number_setup_runs_very_poor_migration(monkeypatch):
    from unittest.mock import MagicMock
    from custom_components.universal_room_automation import number as nm
    calls = []
    monkeypatch.setattr(nm, "migrate_retire_very_poor_drain",
                        lambda h, e: calls.append(e))
    hass = MagicMock()
    hass.data = {}
    entry = _cm_entry()
    try:
        await nm.async_setup_entry(hass, entry, lambda ents, *a, **k: None)
    except Exception:  # noqa: BLE001
        pass
    assert calls == [entry]


# ===========================================================================
# Fix-up 4: HVAC pre-heat SOC gate (D-4) under the evening-sized target
# ===========================================================================

_DEC2_1000 = datetime(2026, 12, 2, 10, 0)   # winter off-peak, next window 17:00


@pytest.mark.parametrize("kwh,soc,target,gate,mode", [
    # 14 kWh → 10 + 1.4*14/36.878*100 = 63.15 → 64; gate min(50, 59) = 50:
    # the same gate as today's cap 90 (min(50, 85) = 50) → no change.
    (14.0, 50, 64, 50, "normal"),
    (14.0, 51, 64, 50, "pre_heat"),
    # 4 kWh → 10 + 15.19 = 25.19 → 26 (drain floor 20 lower); gate 21: SOC 30
    # now publishes pre_heat where today (gate 50) it read normal.
    (4.0, 30, 26, 21, "pre_heat"),
    (4.0, 21, 26, 21, "normal"),
])
def test_preheat_gate_evening_window(kwh, soc, target, gate, mode, monkeypatch):
    from test_ec_strategy_revision_b1 import _hvac_ec
    strat, _ = _make(soc=soc)
    _push(strat, _DEC2_1000, kwh=kwh, key=("winter", 17, 21))
    strat._prepeak_preserve_enabled = False
    strat.determine_mode("off_peak", "winter", now=_DEC2_1000)
    assert strat._tick_effective_buffer_target == target
    ec = _hvac_ec(strat, monkeypatch)
    assert ec._preheat_soc_gate() == gate
    ec._update_hvac_constraint("off_peak")
    assert ec._hvac_constraint_mode == mode


def test_drop_retired_cm_option_keys():
    """REV 4 B: the very_poor options key is dropped (one update); a clean
    entry is not written at all (idempotent)."""
    # The package __init__ is stubbed in the unit suite: exec the REAL
    # helper + its constant from source (AST slice), then drive it.
    import ast
    import logging
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "custom_components"
           / "universal_room_automation" / "__init__.py").read_text()
    keep = [n for n in ast.parse(src).body if (
        isinstance(n, ast.FunctionDef) and n.name == "_drop_retired_cm_option_keys")
        or (isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "RETIRED_CM_OPTION_KEYS")]
    assert len(keep) == 2
    ns = {"_LOGGER": logging.getLogger("t")}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "__init__", "exec"), ns)
    ura = SimpleNamespace(_drop_retired_cm_option_keys=ns["_drop_retired_cm_option_keys"])
    updates = []
    hass = SimpleNamespace(config_entries=SimpleNamespace(
        async_update_entry=lambda e, options: updates.append(options)))
    entry = SimpleNamespace(options={"energy_offpeak_drain_very_poor": 40, "x": 1})
    ura._drop_retired_cm_option_keys(hass, entry)
    assert updates == [{"x": 1}]
    ura._drop_retired_cm_option_keys(hass, SimpleNamespace(options={"x": 1}))
    assert len(updates) == 1


# ===========================================================================
# Fix-up 1: savings RTE = the one accessor; fix-up 2: F4 trip-wire
# ===========================================================================


def test_savings_rte_follows_setting():
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._battery = SimpleNamespace(round_trip_efficiency=0.77)
    assert c._ARBITRAGE_RTE == pytest.approx(0.77)
    c2 = EnergyCoordinator.__new__(EnergyCoordinator)
    assert c2._ARBITRAGE_RTE == pytest.approx(0.85)   # no strategy → default


def _shed_ec(monkeypatch):
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    state = {"active": False}
    monkeypatch.setattr(EnergyCoordinator, "load_shedding_active",
                        property(lambda self: state["active"]))
    nm = []

    async def _nm(**kw):
        nm.append(kw)
    c._send_nm_alert = _nm
    c.hass = SimpleNamespace(async_create_task=lambda coro: coro.close() or nm.append("task"))
    return c, state, nm


def test_export_load_shed_tripwire_one_notice_per_week(monkeypatch):
    c, state, nm = _shed_ec(monkeypatch)
    d1 = datetime(2026, 7, 15, 17, 0)   # Wednesday, export runs
    c._export_load_shed_tripwire(d1, (True, 22, "export"))
    state["active"] = True
    c._export_load_shed_tripwire(d1.replace(hour=20, minute=30), (False, None, "x"))
    assert nm == ["task"]
    # still active next tick: the same activation, not a new one (edge)
    c._export_load_shed_tripwire(d1.replace(hour=20, minute=35), (False, None, "x"))
    assert len(c._export_shed["events"]) == 1
    state["active"] = False
    c._export_load_shed_tripwire(d1.replace(hour=21), (False, None, "x"))
    state["active"] = True                       # second activation, same week
    c._export_load_shed_tripwire(d1.replace(hour=21, minute=5), (False, None, "x"))
    assert nm == ["task"]
    assert len(c._export_shed["events"]) == 2


def test_export_load_shed_tripwire_ignores_non_export_days(monkeypatch):
    c, state, nm = _shed_ec(monkeypatch)
    state["active"] = True
    c._export_load_shed_tripwire(datetime(2026, 7, 15, 20, 30), (False, None, "x"))
    assert nm == []


@pytest.mark.asyncio
async def test_reconcile_tick_runs_load_shed_tripwire():
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    from custom_components.universal_room_automation.domain_coordinators.energy_tou import (
        TOURateEngine,
    )
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._tou = TOURateEngine()
    c._battery = SimpleNamespace(_dtg_configured=False, _dtg_leg_healthy=False)
    c._dtg_tick_capture = (True, 22, "export")
    c._dtg = SimpleNamespace(configured=False, healthy=lambda d: False)
    seen = []
    c._export_load_shed_tripwire = lambda now, cap: seen.append(cap)
    await c._dtg_reconcile_tick()
    assert seen == [(True, 22, "export")]


# ===========================================================================
# REV 4 A (operator option A): solar fills to 100, GRID buy bounded by cap
# ===========================================================================


@pytest.mark.parametrize("cap,planned,expect", [(90, True, 90), (100, True, 100), (90, False, None)])
def test_export_day_sets_grid_cap(cap, planned, expect):
    strat, _ = _summer(cap=cap, now=_JUL15_0900)
    strat._peak_export_enabled = planned
    strat.determine_mode("off_peak", "summer", now=_JUL15_0900)
    assert strat._tick_export_grid_cap == expect


@pytest.mark.parametrize("cap,soc,cfg", [
    # Fix-up D-LOW-2: stop one tick of max-rate charge early:
    # 30.72 kW x 5 min / 60 = 2.56 kWh / 40 kWh = 6.4 % → cap 90 stops at
    # 83.6, cap 100 at 93.6.
    (90, 83.0, True),    # below cap - tick: the grid buy proceeds
    (90, 84.0, False),   # within one tick of the cap: grid stops
    (90, 95.0, False),   # cap=90 extreme: target 100 never buys past 90
    (100, 93.0, True),
    (100, 94.0, False),
])
def test_grid_buy_stops_at_cap_on_export_day(cap, soc, cfg):
    strat, hass = _summer(soc=soc, cap=cap)
    strat._tick_soc_source = "envoy"
    strat._tick_export_grid_cap = cap
    r = strat._result("self_consumption", "fill", "self_consumption",
                      charge_from_grid=True, reserve_level=100)
    assert bool(r.get("charge_from_grid")) is cfg


def test_grid_cap_inert_off_export_day():
    strat, _ = _summer(soc=95.0)
    strat._tick_soc_source = "envoy"
    strat._tick_export_grid_cap = None
    r = strat._result("self_consumption", "fill", "self_consumption",
                      charge_from_grid=True, reserve_level=100)
    assert r.get("charge_from_grid") is True


@pytest.mark.parametrize("floor_in,floor_out,m_in,m_out", [
    (30, 30, 1.6, 1.6), (5, 10, 0.5, 1.0), (99, 60, 3.0, 2.0),
    (None, 20, None, 2.0), ("junk", 20, float("nan"), 2.0),
])
def test_export_option_setters_clamp(floor_in, floor_out, m_in, m_out):
    """REV 4 B: export floor 10-60 (default 20), safety margin 1.0-2.0
    (default 2.0, REV 6), from the Energy options' Advanced section."""
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    strat, _ = _make()
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = strat
    ec.set_peak_export_floor(floor_in)
    ec.set_export_need_margin(m_in)
    assert strat._peak_export_floor == floor_out
    assert strat._export_need_margin == pytest.approx(m_out)


def test_export_grid_cap_entry_reset():
    """A planned tick sets the cap; the next tick without a plan clears it
    (per-tick value, so a stale cap never gates a later non-export buy)."""
    strat, _ = _summer(cap=90, now=_JUL15_0900)
    strat.determine_mode("off_peak", "summer", now=_JUL15_0900)
    assert strat._tick_export_grid_cap == 90
    strat._peak_export_enabled = False
    strat.determine_mode("off_peak", "summer", now=_JUL15_0900)
    assert strat._tick_export_grid_cap is None


def test_status_attr_audit_cuts():
    """REV 4 C: stale / duplicate attributes are gone from the strategy
    sensor; the kept ones are present."""
    strat, _ = _make()
    strat.determine_mode("off_peak", "winter", now=datetime(2026, 12, 1, 21, 0))
    st = strat.get_status()
    for cut in ("effective_peak_buffer_target", "prepeak_preserve_enabled",
                "battery_rte_setting", "battery_rte_measured",
                "battery_rte_measured_at", "battery_rte_measured_days"):
        assert cut not in st, cut
    assert "very_poor" not in st["drain_targets"]
    assert "very_poor" not in st["drain_targets_effective"]
    for kept in ("peak_buffer_target", "arbitrage_target", "peak_buffer_target_operator",
                 "buffer_need_enabled", "prepeak_preserve_floor"):
        assert kept in st, kept


# ===========================================================================
# Tier-3 review fix-up (A/B/D): DTG reconciler lifecycle + health
# ===========================================================================


def _loop_coord(monkeypatch, strat, dtg, clock):
    """A REAL EnergyCoordinator decision cycle (`_async_decision_cycle` →
    finally → REAL `_dtg_reconcile_tick` → REAL DtgReconciler) around the
    REAL BatteryStrategy. The body stub does exactly the production body's
    determine_mode + capture (anchored separately in test_ec_outage_ledger
    `test_cycle_body_captures_dtg_desired`)."""
    from homeassistant.util import dt as dt_util
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    from custom_components.universal_room_automation.domain_coordinators.energy_tou import (
        TOURateEngine,
    )
    monkeypatch.setattr(dt_util, "now", lambda *a, **k: clock[0], raising=False)
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c.hass = SimpleNamespace(data={})
    c._enabled = True
    c._ec_stopping = False
    c._cycle_in_flight = False
    c._push_bill_forecast_inputs = lambda: None
    c._maybe_schedule_utility_refresh = lambda: None
    c._maybe_schedule_forecast_refresh = lambda: None
    c._tou_boundary_unsub = object()
    c._tou = TOURateEngine()
    c._battery = strat
    c._dtg = dtg
    c._observation_mode = False

    async def _body():
        strat.determine_mode("peak", "summer", now=clock[0])
        c._dtg_tick_capture = tuple(strat._tick_dtg_desired)
    c._decision_cycle_body = _body
    return c


@pytest.mark.asyncio
async def test_dtg_loop_steady_on_until_stop_then_one_off(monkeypatch):
    """Fix-up A-CRIT-1 / B-HIGH-1 / D-HIGH-1: 5-min ticks from 17:00, SOC
    falls 3 points a tick from 80 (stop 43; OFF once SOC <= 44, i.e. 80 - 3 x
    12 = 44 at tick 12). The switch follows the service calls. Expect one ON
    at tick 0, no switch writes until tick 12, one OFF, then nothing."""
    from test_ec_strategy_revision_b1 import _SOC
    strat, mh = _summer()
    hass = _RHass(sw="off")
    dtg, _ = _rec(hass)
    strat._dtg_leg_healthy = dtg.healthy(_DAY)
    clock = [_JUL15_1700]
    c = _loop_coord(monkeypatch, strat, dtg, clock)
    sw_calls = []
    for i in range(18):
        clock[0] = _JUL15_1700 + timedelta(minutes=5 * i)
        mh.set_state(_SOC, str(80.0 - 3 * i))
        n = len(hass.calls)
        await c._async_decision_cycle()
        sw_calls += [(i, x[1]) for x in hass.calls[n:]
                     if x[0] == "switch" and x[2]["entity_id"] == _SW]
    assert sw_calls == [(0, "turn_on"), (12, "turn_off")]


@pytest.mark.asyncio
async def test_dtg_healthy_means_not_failing():
    """Fix-up A-CRIT-1: a tick that just wrote is still healthy; only the
    N-th consecutive unconfirmed tick makes it unhealthy."""
    hass = _RHass(sw="off", land=False)
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert r.healthy(_DAY) is True       # 1 unconfirmed
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert r.healthy(_DAY) is True       # 2
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert r.healthy(_DAY) is False      # 3 = DTG_MISMATCH_TICKS_UNHEALTHY


@pytest.mark.asyncio
async def test_dtg_teardown_during_suspended_cycle_never_rearms(monkeypatch):
    """Fix-up D-HIGH-2 / B-MED-1: a cycle is suspended inside its ON write;
    teardown disarms meanwhile; when the write lands the reconciler turns it
    straight back OFF, and the cycle's later ticks never write ON."""
    import asyncio
    strat, _ = _summer()
    gate = asyncio.Event()

    class _SlowHass(_RHass):
        async def _call(self, domain, service, data, blocking=False):
            if (domain, service) == ("switch", "turn_on"):
                await gate.wait()
            return await super()._call(domain, service, data, blocking)
    hass = _SlowHass(sw="off")
    dtg, _ = _rec(hass)
    clock = [_JUL15_1700]
    c = _loop_coord(monkeypatch, strat, dtg, clock)
    task = asyncio.ensure_future(c._async_decision_cycle())
    for _ in range(20):
        await asyncio.sleep(0)
    assert dtg._in_flight is True
    await dtg.async_disarm(_JUL15_1700)       # teardown while suspended
    gate.set()
    await task
    assert hass._st[_SW].state == "off"
    assert hass.calls[-1] == ("switch", "turn_off", {"entity_id": _SW})
    n = len(hass.calls)
    await c._async_decision_cycle()            # a late tick
    assert ("switch", "turn_on", {"entity_id": _SW}) not in hass.calls[n:]


@pytest.mark.asyncio
async def test_reconcile_tick_forces_off_when_stopping(monkeypatch):
    """Fix-up D-HIGH-2: `_ec_stopping` forces the capture OFF."""
    strat, _ = _summer()
    hass = _RHass(sw="on")
    dtg, _ = _rec(hass)
    clock = [_JUL15_1700]
    c = _loop_coord(monkeypatch, strat, dtg, clock)
    c._ec_stopping = True
    c._dtg_tick_capture = (True, 43, "export")
    await c._dtg_reconcile_tick()
    assert hass.calls == [("switch", "turn_off", {"entity_id": _SW})]


@pytest.mark.asyncio
async def test_ha_stop_job_disarms_dtg(monkeypatch):
    """Fix-up B-MED-2: the Stage-1 stop job disarms (bounded)."""
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._stop_persist_done = False
    c._cancel_actuation_timers = lambda: None
    c._cycle_in_flight = False

    async def _persist():
        return None
    c._async_persist_state = _persist
    c._battery = SimpleNamespace(_peak_export_enabled=True)
    hass = _RHass(sw="on")
    c._dtg, _ = _rec(hass)
    await c._async_persist_on_stop()
    assert hass.calls == [("switch", "turn_off", {"entity_id": _SW})]
    assert c._dtg.closed is True


@pytest.mark.asyncio
async def test_ha_stop_disarm_bounded_by_timeout(monkeypatch):
    """A hung cloud call cannot hold HA shutdown past the bound."""
    import asyncio
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    import importlib
    # The energy_const the coordinator's package resolves at call time.
    _ek = importlib.import_module(
        EnergyCoordinator.__module__.rsplit(".", 1)[0] + ".energy_const")
    monkeypatch.setattr(_ek, "DTG_STOP_DISARM_TIMEOUT_S", 0.05)

    class _Hang(_RHass):
        async def _call(self, *a, **k):
            await asyncio.sleep(3600)
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._battery = SimpleNamespace(_peak_export_enabled=True)
    c._dtg, _ = _rec(_Hang(sw="on"))
    await asyncio.wait_for(c._disarm_dtg_bounded(), 2.0)


@pytest.mark.asyncio
async def test_dtg_reconcile_timeout_counts_as_failure(monkeypatch):
    """Fix-up B-MED-3: a hanging service never blocks past
    DTG_RECONCILE_TIMEOUT_S; each timeout is an unconfirmed tick, the 3rd
    latches the leg unhealthy."""
    import asyncio
    _dk = DtgReconciler._limit_step.__globals__["_k"]
    monkeypatch.setattr(_dk, "DTG_RECONCILE_TIMEOUT_S", 0.05)

    class _Hang(_RHass):
        async def _call(self, *a, **k):
            await asyncio.sleep(3600)
    r, notes = _rec(_Hang(sw="off"))
    for _ in range(3):
        out = await asyncio.wait_for(r.reconcile(
            _JUL15_1700, (True, 22, "e"), observation_mode=False,
            in_summer_peak=True), 2.0)
        assert out["action"] == "timeout"
    assert r.healthy(_DAY) is False
    assert r._in_flight is False


@pytest.mark.asyncio
async def test_no_outside_peak_alert_on_expected_post_window_off():
    """Fix-up A-MED-2: URA armed it today → the 20:00 OFF is expected, no
    high NM; if that OFF write FAILS the alert fires."""
    hass = _RHass(sw="off")
    r, notes = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    t20 = datetime(2026, 7, 15, 20, 0)
    await r.reconcile(t20, (False, None, "x"), observation_mode=False,
                      in_summer_peak=False)
    assert notes == []
    assert hass._st[_SW].state == "off"
    # failure variant
    hass2 = _FailHass(("switch", "turn_off"), sw="off")
    r2, notes2 = _rec(hass2)
    await r2.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                       in_summer_peak=True)
    await r2.reconcile(t20, (False, None, "x"), observation_mode=False,
                       in_summer_peak=False)
    assert notes2 == [("Battery export schedule armed outside peak", "high")]


@pytest.mark.asyncio
async def test_feature_off_leaves_operator_arming_alone():
    """Fix-up B-LOW-1: Summer Peak Export OFF and URA did not arm it today
    → no read-driven write (v5.108.49 G2: one medium stray-armed notice);
    URA-armed today → OFF."""
    hass = _RHass(sw="on")
    r, notes = _rec(hass)
    await r.reconcile(_JUL15_1700, (False, None, "x"), observation_mode=False,
                      in_summer_peak=True, feature_enabled=False)
    assert hass.calls == []
    assert notes == [("Battery export schedule armed outside URA", "medium")]
    r.armed_day = _DAY
    await r.reconcile(_JUL15_1700, (False, None, "x"), observation_mode=False,
                      in_summer_peak=True, feature_enabled=False)
    assert hass.calls == [("switch", "turn_off", {"entity_id": _SW})]


@pytest.mark.asyncio
async def test_disarm_feature_off_respects_operator_arming():
    hass = _RHass(sw="on")
    r, _ = _rec(hass)
    await r.async_disarm(_JUL15_1700, feature_enabled=False)
    assert hass.calls == []
    r2, _ = _rec(hass)
    r2.armed_day = _DAY
    await r2.async_disarm(_JUL15_1700, feature_enabled=False)
    assert hass.calls == [("switch", "turn_off", {"entity_id": _SW})]


@pytest.mark.asyncio
async def test_reconcile_tick_uses_arm_ahead_probe(monkeypatch):
    """Fix-up B-LOW-3: with DTG_ARM_AHEAD_S 120, a 15:59 tick is inside the
    window for the ON gate and the trip-wire (no outside-peak NM)."""
    import importlib
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    _ek = importlib.import_module(
        EnergyCoordinator.__module__.rsplit(".", 1)[0] + ".energy_const")
    monkeypatch.setattr(_ek, "DTG_ARM_AHEAD_S", 120)
    strat, _ = _summer()
    hass = _RHass(sw="on")
    dtg, notes = _rec(hass)
    clock = [datetime(2026, 7, 15, 15, 59)]
    c = _loop_coord(monkeypatch, strat, dtg, clock)
    c._dtg_tick_capture = (True, 43, "export")
    await c._dtg_reconcile_tick()
    assert notes == []
    assert ("switch", "turn_off", {"entity_id": _SW}) not in hass.calls


@pytest.mark.asyncio
async def test_dtg_armed_day_persisted_and_restored():
    """B-LOW-1 marker: saved once on change, restored at boot."""
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    from custom_components.universal_room_automation.const import DOMAIN
    store = {}

    class _DB:
        async def save_energy_state(self, k, v):
            store[k] = v

        async def restore_energy_state(self, k):
            return store.get(k)
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c.hass = SimpleNamespace(data={DOMAIN: {"database": _DB()}})
    c._dtg = SimpleNamespace(armed_day=_DAY)
    await c._save_dtg_armed_day(c._dtg)
    assert store == {ec_k.DTG_ARMED_DAY_STATE_KEY: "2026-07-15"}
    c2 = EnergyCoordinator.__new__(EnergyCoordinator)
    c2.hass = c.hass
    c2._dtg = SimpleNamespace(armed_day=None)
    await c2._restore_dtg_armed_day()
    assert c2._dtg.armed_day == _DAY


def test_load_shed_tripwire_dedups_rolling_7_days():
    """Fix-up B-LOW-2: an event on Sunday 07-19 notifies once; Monday 07-20
    (new ISO week) does not notify again; 7 days later it may."""
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    sent = []
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c.hass = SimpleNamespace(async_create_task=lambda co: (sent.append(1), co.close()))

    async def _nm(**kw):
        return None
    c._send_nm_alert = _nm
    shed = {"on": False}
    type(c)  # noqa: B018
    c.__dict__["_ls_override"] = shed
    import custom_components.universal_room_automation.domain_coordinators.energy as em
    orig = em.EnergyCoordinator.load_shedding_active
    try:
        em.EnergyCoordinator.load_shedding_active = property(
            lambda self: self.__dict__["_ls_override"]["on"])
        sun = datetime(2026, 7, 19, 17, 0)
        c._export_load_shed_tripwire(sun, (True, 43, "export"))
        shed["on"] = True
        c._export_load_shed_tripwire(sun, (True, 43, "export"))
        assert len(sent) == 1
        shed["on"] = False
        mon = datetime(2026, 7, 20, 17, 0)
        c._export_load_shed_tripwire(mon, (True, 43, "export"))
        shed["on"] = True
        c._export_load_shed_tripwire(mon, (True, 43, "export"))
        assert len(sent) == 1
    finally:
        em.EnergyCoordinator.load_shedding_active = orig


@pytest.mark.asyncio
@pytest.mark.parametrize("old,expect", [("off", False), ("on", True)])
async def test_switch_merge_merged_entry_missing_comes_up_off(
    monkeypatch, old, expect,
):
    """Fix-up D-LOW-3: R1 saved OFF and NO merged registry entry (no stored
    state to rewrite) → the merged switch's first add sets the flag OFF."""
    from custom_components.universal_room_automation import switch as sw
    from custom_components.universal_room_automation.const import DOMAIN
    energy = SimpleNamespace(
        buffer_need_enabled=True,
        register_sub_switch_for_restore_accounting=lambda s: None,
        notify_sub_switch_restore_complete=lambda: None,
    )
    hass = SimpleNamespace(data={DOMAIN: {"coordinator_manager": SimpleNamespace(
        coordinators={"energy": energy})}})
    _merge_env(monkeypatch, old, new_exists=False, hass=hass)
    ent = sw.ECBufferNeedSwitch(hass, SimpleNamespace(data={}, options={}))

    async def _none():
        return None

    async def _noop(self):
        return None
    monkeypatch.setattr(ent, "async_get_last_state", _none)
    monkeypatch.setattr(ent, "async_on_remove", lambda f: None)
    # The forced OFF now lands through the normal restore path, which
    # writes state (RESTORE-STATE-HA2026-11-COMPAT-1).
    monkeypatch.setattr(ent, "async_write_ha_state", lambda: None)
    import homeassistant.helpers.dispatcher as disp
    monkeypatch.setattr(disp, "async_dispatcher_connect", lambda *a, **k: (lambda: None))
    monkeypatch.setattr(sw.RestoreEntity, "async_added_to_hass", _noop, raising=False)
    await ent.async_added_to_hass()
    assert energy.buffer_need_enabled is expect


def test_shortfall_watch_need_is_tallied_value_not_close_time():
    """Fix-up A-LOW-3: the watch stamps the need sized at the last
    pre-window tally (36), not the value current at close time (99)."""
    strat, _ = _make()
    t = datetime(2026, 12, 1, 21, 0)
    win = strat.buffer_need_window(t, "off_peak")
    assert win is not None
    strat._buffer_need_value = 36
    strat._tally_buffer_need_night(t, "off_peak", "need")
    strat._buffer_need_value = 99
    strat._tally_buffer_need_night(win[0], "off_peak", "cap_window")
    assert strat._r2_shortfall_watch["need"] == 36


@pytest.mark.asyncio
async def test_measurer_saves_before_notify(monkeypatch):
    """Fix-up A-LOW-5: a raising notify cannot lose the result."""
    m, strat, _ = _measurer(monkeypatch)
    saved = []

    async def _save():
        saved.append(m._last_warn_month)
    m._save = _save

    async def _boom(t, msg, s):
        raise RuntimeError("nm down")
    m._notify = _boom
    await m.async_run(datetime(2026, 12, 2, 0, 0))
    assert saved == ["2026-12"]


@pytest.mark.asyncio
async def test_closed_reconciler_never_writes_on():
    """Fix-up D-HIGH-2: after disarm, a reconcile with desire ON (e.g. a
    capture taken before teardown) writes nothing ON."""
    hass = _RHass(sw="off")
    r, _ = _rec(hass)
    await r.async_disarm(_JUL15_1700)
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert ("switch", "turn_on", {"entity_id": _SW}) not in hass.calls


@pytest.mark.asyncio
async def test_select_failure_blocks_limit_write_and_latches_after_three():
    """Fix-up D-MED-3: a failed schedule-type select means no limit write;
    three failed arm preparations latch the leg unhealthy."""
    hass = _FailHass(("select", "select_option"), sw="off")
    r, _ = _rec(hass)
    for i in range(3):
        await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                          in_summer_peak=True)
        assert r.healthy(_DAY) is (i < 2)
    assert not any(c[0] == "number" for c in hass.calls)


@pytest.mark.asyncio
async def test_reconcile_tick_persists_armed_day(monkeypatch):
    """The cycle's reconcile tick saves the armed-by-URA day after an ON."""
    from custom_components.universal_room_automation.const import DOMAIN
    store = {}

    class _DB:
        async def save_energy_state(self, k, v):
            store[k] = v
    strat, _ = _summer()
    hass = _RHass(sw="off")
    dtg, _ = _rec(hass)
    clock = [_JUL15_1700]
    c = _loop_coord(monkeypatch, strat, dtg, clock)
    c.hass = SimpleNamespace(data={DOMAIN: {"database": _DB()}})
    await c._async_decision_cycle()
    assert store == {ec_k.DTG_ARMED_DAY_STATE_KEY: "2026-07-15"}


@pytest.mark.asyncio
async def test_already_on_with_failed_limit_rewrite_stands_down():
    """Fix-up D-MED-3: switch already ON, live limit 15 below the stop 22
    and the rewrite fails → OFF (never export below the stop)."""
    hass = _FailHass(("number", "set_value"), sw="on")
    hass._st[_LIM].state = "15"
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert hass.calls[-1] == ("switch", "turn_off", {"entity_id": _SW})


@pytest.mark.asyncio
async def test_restart_restores_armed_day_before_first_reconcile(monkeypatch):
    """B-LOW-1 after a restart: URA armed it today (persisted), the feature
    is now OFF, the switch reads ON → the first tick restores the marker and
    turns it OFF (an operator's own arming would be left alone)."""
    from custom_components.universal_room_automation.const import DOMAIN

    class _DB:
        async def restore_energy_state(self, k):
            return "2026-07-15" if k == ec_k.DTG_ARMED_DAY_STATE_KEY else None

        async def save_energy_state(self, k, v):
            return None
    strat, _ = _summer()
    strat._peak_export_enabled = False
    hass = _RHass(sw="on")
    dtg, _ = _rec(hass)
    clock = [_JUL15_1700]
    c = _loop_coord(monkeypatch, strat, dtg, clock)
    c.hass = SimpleNamespace(data={DOMAIN: {"database": _DB()}})
    await c._async_decision_cycle()
    assert hass.calls == [("switch", "turn_off", {"entity_id": _SW})]


def test_grid_cap_margin_uses_configured_decision_interval():
    """D-LOW-2: a 10-min configured interval doubles the margin:
    30.72 x 10 / 60 = 5.12 kWh / 40 = 12.8 % → cap 90 stops at 77.2, so
    SOC 78 no longer buys (it would at the 5-min default, stop 83.6)."""
    strat, _ = _summer(soc=78.0, cap=90)
    strat._tick_soc_source = "envoy"
    strat._tick_export_grid_cap = 90
    strat._decision_interval_min = 10
    r = strat._result("self_consumption", "fill", "self_consumption",
                      charge_from_grid=True, reserve_level=100)
    assert bool(r.get("charge_from_grid")) is False
    strat._decision_interval_min = None
    r = strat._result("self_consumption", "fill", "self_consumption",
                      charge_from_grid=True, reserve_level=100)
    assert bool(r.get("charge_from_grid")) is True


# ===========================================================================
# Review C fix-up (GREEN findings 1-19, 22, 25): one behavioural anchor per
# site the per-site mutation pass left unanchored. Every expected value is a
# hand literal (never the imported constant).
# ===========================================================================


async def _number_setup_entities():
    from unittest.mock import MagicMock
    from custom_components.universal_room_automation import number as nm
    hass = MagicMock()
    hass.data = {}
    added = []
    await nm.async_setup_entry(hass, _cm_entry(),
                               lambda ents, *a, **k: added.extend(ents))
    return nm, added


@pytest.mark.asyncio
async def test_number_setup_creates_battery_efficiency_number():
    """Finding 1 (wire-in): the CM number setup builds exactly one RTE
    Number, with the production unique_id."""
    nm, added = await _number_setup_entities()
    rte = [e for e in added if isinstance(e, nm.BatteryRoundTripEfficiencyNumber)]
    assert len(rte) == 1
    assert rte[0].unique_id == "universal_room_automation_energy_battery_rte"


@pytest.mark.asyncio
async def test_number_setup_builds_no_very_poor_drain_number():
    """Finding 17: the retired very_poor drain Number is not built; the four
    remaining tiers are."""
    nm, added = await _number_setup_entities()
    uids = sorted(e.unique_id for e in added if isinstance(e, nm.OffPeakDrainNumber))
    assert uids == [
        "universal_room_automation_energy_offpeak_drain_excellent",
        "universal_room_automation_energy_offpeak_drain_good",
        "universal_room_automation_energy_offpeak_drain_moderate",
        "universal_room_automation_energy_offpeak_drain_poor",
    ]
    assert not any(
        e.unique_id == "universal_room_automation_energy_offpeak_drain_very_poor"
        for e in added)


def test_very_poor_migration_matches_literal_unique_id(monkeypatch):
    """Finding 16: the registry is seeded with the LITERAL production
    unique_id (not the module constant), so a wrong constant goes RED."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.universal_room_automation import number as nm
    removed = []
    reg = SimpleNamespace(
        async_get_entity_id=lambda d, p, uid: (
            "number.ura_vp"
            if (d, p, uid) == ("number", "universal_room_automation",
                               "universal_room_automation_energy_offpeak_drain_very_poor")
            else None),
        async_remove=removed.append,
    )
    monkeypatch.setattr(er, "async_get", lambda hass: reg)
    nm.migrate_retire_very_poor_drain(None, SimpleNamespace(options={}))
    assert removed == ["number.ura_vp"]


def _rte_number(options):
    from custom_components.universal_room_automation import number as nm
    updates = []
    pushed = []
    energy = SimpleNamespace(set_battery_rte=pushed.append)
    hass = SimpleNamespace(
        data={"universal_room_automation": {
            "coordinator_manager": SimpleNamespace(coordinators={"energy": energy})}},
        config_entries=SimpleNamespace(
            async_update_entry=lambda e, options: updates.append(dict(options))),
    )
    entry = SimpleNamespace(data={}, options=dict(options))
    ent = nm.BatteryRoundTripEfficiencyNumber(hass, entry)
    ent.async_write_ha_state = lambda: None
    return ent, pushed, updates


@pytest.mark.parametrize("opts,expect", [
    ({}, 0.85),                                   # default
    ({"energy_battery_rte": 0.9}, 0.9),           # seeded from options
    ({"energy_battery_rte": 0.5}, 0.70),          # clamped up to min
    ({"energy_battery_rte": 1.5}, 0.98),          # clamped down to max
    ({"energy_battery_rte": float("nan")}, 0.85),  # NaN → default
    ({"energy_battery_rte": "junk"}, 0.85),       # junk → default
])
def test_rte_number_seed_from_options(opts, expect):
    """Finding 2: _ECKnobNumber init — options seed, both clamps, NaN,
    junk, default; range 0.70-0.98."""
    ent, _, _ = _rte_number(opts)
    assert ent.native_value == pytest.approx(expect)
    assert (ent.native_min_value, ent.native_max_value) == (0.70, 0.98)


@pytest.mark.parametrize("value,expect", [(0.9, 0.9), (0.5, 0.70), (1.5, 0.98)])
@pytest.mark.asyncio
async def test_rte_number_set_clamps_pushes_and_writes_back(value, expect):
    """Finding 2: set clamps at both ends, pushes the clamped value to
    `set_battery_rte` (the energy stub has ONLY that setter), and writes it
    back to entry.options under `energy_battery_rte`, keeping other keys."""
    ent, pushed, updates = _rte_number({"other": 1})
    await ent.async_set_native_value(value)
    assert ent.native_value == pytest.approx(expect)
    assert pushed == [pytest.approx(expect)]
    assert updates == [{"other": 1, "energy_battery_rte": pytest.approx(expect)}]


@pytest.mark.asyncio
async def test_reconcile_tick_feature_off_leaves_operator_arming_alone(monkeypatch):
    """Finding 4: through the REAL EC decision cycle + REAL reconciler, with
    Summer Peak Export OFF and the operator's DTG switch ON (URA did not arm
    it), in a summer peak hour → no service call at all."""
    strat, _ = _summer()
    strat._peak_export_enabled = False
    hass = _RHass(sw="on")
    dtg, notes = _rec(hass)
    c = _loop_coord(monkeypatch, strat, dtg, [_JUL15_1700])
    await c._async_decision_cycle()
    await c._async_decision_cycle()
    # v5.108.49 G2: no write, exactly one medium stray-armed notice per day.
    assert hass.calls == []
    assert notes == [("Battery export schedule armed outside URA", "medium")]
    assert hass._st[_SW].state == "on"


@pytest.mark.asyncio
async def test_stop_disarm_feature_off_leaves_operator_arming_alone():
    """Finding 5 (HA-stop path → `_disarm_dtg_bounded`): feature OFF +
    operator-armed switch → no turn_off."""
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._stop_persist_done = False
    c._cancel_actuation_timers = lambda: None
    c._cycle_in_flight = False

    async def _persist():
        return None
    c._async_persist_state = _persist
    c._battery = SimpleNamespace(_peak_export_enabled=False)
    hass = _RHass(sw="on")
    c._dtg, _ = _rec(hass)
    await c._async_persist_on_stop()
    assert hass.calls == []
    assert c._dtg.closed is True


def _teardown_shell(battery, dtg, measurer=None):
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._stop_save_unsub = None
    c._cancel_actuation_timers = lambda: None
    c._stop_persist_done = True
    c._cancel_utility_refresh = lambda: None
    c._cancel_listeners = lambda: None
    c._battery = battery
    c._dtg = dtg
    if measurer is not None:
        c._rte_measurer = measurer
    return c


@pytest.mark.asyncio
async def test_teardown_disarm_feature_off_leaves_operator_arming_alone():
    """Finding 5 (teardown path → `_disarm_dtg_bounded`)."""
    hass = _RHass(sw="on")
    dtg, _ = _rec(hass)
    c = _teardown_shell(SimpleNamespace(_peak_export_enabled=False), dtg)
    await c.async_teardown()
    assert hass.calls == []
    assert dtg.closed is True


@pytest.mark.parametrize("configured,healthy", [(False, False), (True, False)])
@pytest.mark.asyncio
async def test_reconcile_tick_pushes_unconfigured_and_unhealthy(configured, healthy):
    """Finding 6: the leg state pushed back to the strategy carries False
    (strategy starts True/True so a forced-True push stays True → RED)."""
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    from custom_components.universal_room_automation.domain_coordinators.energy_tou import (
        TOURateEngine,
    )
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._tou = TOURateEngine()
    c._observation_mode = False
    c._dtg_armed_day_loaded = True
    c.hass = SimpleNamespace(data={})
    c._battery = SimpleNamespace(_dtg_configured=True, _dtg_leg_healthy=True,
                                 _peak_export_enabled=True)
    c._dtg_tick_capture = (False, None, "x")
    c._dtg = SimpleNamespace(configured=configured, healthy=lambda d: healthy,
                             reconcile=AsyncMock(), armed_day=None)
    await c._dtg_reconcile_tick()
    assert (c._battery._dtg_configured, c._battery._dtg_leg_healthy) == (
        configured, healthy)


def _peak_fc_coord(monkeypatch, results):
    """Producer harness: `results[hour]` = (kwh, days) per one-hour window."""
    from custom_components.universal_room_automation.domain_coordinators import (
        energy_forecast_tomorrow as eft,
    )
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator, _DOMAIN,
    )

    def _fake(rows, *, start_hour, end_hour, **kw):
        return results[start_hour]
    monkeypatch.setattr(eft, "window_net_load_forecast", _fake)
    strat, _ = _make()
    strat._peak_export_enabled = True
    db = SimpleNamespace(get_energy_history_window_rows=AsyncMock(return_value=[]))
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._battery = strat
    c.hass = SimpleNamespace(data={_DOMAIN: {"database": db}})
    return c, strat, db


@pytest.mark.asyncio
async def test_peak_export_forecast_skipped_when_export_off(monkeypatch):
    """Finding 9 (enabled gate): summer peak day, switch OFF → no DB read."""
    c, strat, db = _peak_fc_coord(monkeypatch, {h: (1.0, 14) for h in range(16, 20)})
    strat._peak_export_enabled = False
    await c._refresh_peak_export_forecast(_JUL15_0900)
    db.get_energy_history_window_rows.assert_not_called()
    assert strat._peak_export_forecast is None


@pytest.mark.asyncio
async def test_peak_export_forecast_once_per_day(monkeypatch):
    """Finding 9 (daily gate): a second refresh the same day reads nothing."""
    c, strat, db = _peak_fc_coord(monkeypatch, {h: (1.0, 14) for h in range(16, 20)})
    await c._refresh_peak_export_forecast(_JUL15_0900)
    await c._refresh_peak_export_forecast(datetime(2026, 7, 15, 10, 0))
    assert db.get_energy_history_window_rows.await_count == 1


@pytest.mark.asyncio
async def test_peak_export_forecast_none_hour_and_min_days(monkeypatch):
    """Finding 9: one hour without a forecast → hourly None; the pushed
    days are the MIN over hours (14, 9, 12, 14 → 9)."""
    c, strat, _ = _peak_fc_coord(monkeypatch, {
        16: (1.0, 14), 17: (None, 9), 18: (1.0, 12), 19: (1.0, 14)})
    await c._refresh_peak_export_forecast(_JUL15_0900)
    assert strat._peak_export_forecast["hourly"] is None
    c2, strat2, _ = _peak_fc_coord(monkeypatch, {
        16: (1.0, 14), 17: (2.0, 9), 18: (1.0, 12), 19: (1.0, 14)})
    await c2._refresh_peak_export_forecast(_JUL15_0900)
    assert strat2._peak_export_forecast["hourly"] == {16: 1.0, 17: 2.0, 18: 1.0, 19: 1.0}
    assert strat2._peak_export_forecast["days"] == 9


@pytest.mark.asyncio
async def test_teardown_cancels_pending_rte_measurement(monkeypatch):
    """Finding 10: EC teardown cancels the measurer's pending task."""
    import asyncio
    m, _, _ = _measurer(monkeypatch)

    async def _hang():
        await asyncio.sleep(3600)
    m._task = asyncio.ensure_future(_hang())
    task = m._task
    c = _teardown_shell(SimpleNamespace(_peak_export_enabled=False), None, m)
    try:
        await c.async_teardown()
        await asyncio.sleep(0)
        assert task.cancelled() is True
        assert m._task is None
    finally:
        task.cancel()


@pytest.mark.asyncio
async def test_measurer_single_flight(monkeypatch):
    """Finding 11: a pending task blocks a second one."""
    m, _, _ = _measurer(monkeypatch, created=datetime(2026, 12, 1, 0, 0))
    m._loaded = True
    made = []

    def _create(coro):
        coro.close()
        made.append(1)
        return SimpleNamespace(done=lambda: False)
    m.hass.async_create_task = _create
    m.maybe_schedule(datetime(2026, 12, 2, 0, 0))
    m.maybe_schedule(datetime(2026, 12, 2, 0, 5))
    assert made == [1]


@pytest.mark.asyncio
async def test_measurer_success_waits_interval_failure_waits_a_day(monkeypatch):
    """Finding 11: a success stamps `_last_success` (next run only after 30
    days); a fail-closed attempt is retried after 1 day, not sooner."""
    m, strat, _ = _measurer(monkeypatch)
    t0 = datetime(2026, 12, 2, 0, 0)
    await m.async_run(t0)
    assert m._last_success == t0
    m._last_attempt = None
    assert m._due(datetime(2026, 12, 31, 23, 59)) is False   # 29.99 days
    assert m._due(datetime(2027, 1, 1, 0, 0)) is True        # 30 days
    # Failure: 10 days of data → fail closed, no success stamp.
    m2, _, _ = _measurer(monkeypatch, rows=_fixture_rows(hours=24 * 10))
    await m2.async_run(t0)
    assert m2._last_success is None
    assert m2._due(datetime(2026, 12, 2, 23, 59)) is False   # < 1 day
    assert m2._due(datetime(2026, 12, 3, 0, 0)) is True      # 1 day


@pytest.mark.asyncio
async def test_dtg_no_arm_when_day_switch_write_fails():
    """Finding 12: Monday's switch is left ON and its turn_off fails →
    no ON write and no save press."""
    hass = _FailHass(("switch", "turn_off"), sw="off")
    hass._st[_DAYS[0]].state = "on"
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert ("switch", "turn_on", {"entity_id": _SW}) not in hass.calls
    assert ("button", "press", {"entity_id": _SAVE}) not in hass.calls


@pytest.mark.asyncio
async def test_dtg_unhealthy_alert_once_per_day():
    """Finding 13: 6 failing ticks → exactly one unhealthy notice."""
    hass = _RHass(sw="off", land=False)
    r, notes = _rec(hass)
    for _ in range(6):
        await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                          in_summer_peak=True)
    assert notes == [("Battery export schedule not responding", "low")]


def test_export_plan_fail_closed_when_dtg_desired_raises():
    """Finding 14: planned is set True, then `dtg_desired` raises → the
    except path forces planned False (no summer fill with DTG off)."""
    strat, _ = _summer(now=_JUL15_0900)

    def _boom(*a, **k):
        raise RuntimeError("x")
    strat.dtg_desired = _boom
    strat.determine_mode("off_peak", "summer", now=_JUL15_0900)
    assert (strat._tick_export_planned, strat._tick_export_reason) == (False, "error")
    assert strat._tick_dtg_desired == (False, None, "error")


@pytest.mark.parametrize("age_s,reason", [(172800, "ok"), (172801, "export_forecast_stale")])
def test_export_stop_level_stale_forecast(age_s, reason):
    """Finding 15: forecast computed 2 days ago is fresh; 2 days + 1 s is
    stale (same date, days 14, so only the age gate can fail)."""
    strat, _ = _summer()
    strat.set_peak_export_forecast(_DAY, dict(_HOURLY), 14,
                                   _JUL15_1700 - timedelta(seconds=age_s))
    assert strat.export_stop_level(_JUL15_1700)[1] == reason


@pytest.mark.asyncio
async def test_disarm_in_flight_writes_off():
    """Finding 18: a disarm while a reconcile is in flight writes OFF even
    with the feature OFF and no URA arming today."""
    hass = _RHass(sw="on")
    r, _ = _rec(hass)
    r._in_flight = True
    await r.async_disarm(_JUL15_1700, feature_enabled=False)
    assert hass.calls == [("switch", "turn_off", {"entity_id": _SW})]


@pytest.mark.asyncio
async def test_reconcile_exception_counts_toward_latch():
    """Finding 19: three raising reconciles latch the leg unhealthy."""
    hass = _RHass(sw="off")
    r, _ = _rec(hass)
    r._reconcile = AsyncMock(side_effect=RuntimeError("x"))
    for _ in range(3):
        out = await r.reconcile(_JUL15_1700, (True, 22, "e"),
                                observation_mode=False, in_summer_peak=True)
        assert out == {"action": "error"}
    assert r.healthy(_DAY) is False


@pytest.mark.asyncio
async def test_dtg_limit_rewritten_when_live_limit_unknown():
    """Finding 22: last write 22, live limit now unreadable → rewrite 22."""
    hass = _RHass(sw="off")
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    hass._st[_LIM].state = "unavailable"
    hass.calls.clear()
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert ("number", "set_value", {"entity_id": _LIM, "value": 22}) in hass.calls


def _rte_rows(charge, discharge, idle=0.1, hours=24 * 21, drop_hour=None):
    """Same 24-h shape as `_fixture_rows` (12 charge h, 6 discharge h, 6
    idle h) with chosen per-hour kWh; `drop_hour` removes that hour's rows."""
    c_rows, d_rows = [{"start": _T0, "sum": 0.0}], [{"start": _T0, "sum": 0.0}]
    c = d = 0.0
    for h in range(1, hours + 1):
        k = (h - 1) % 24
        if k < 12:
            c += charge
        elif k < 18:
            d += discharge
        else:
            c += idle
        if h == drop_hour:
            continue
        c_rows.append({"start": _T0 + 3600 * h, "sum": c})
        d_rows.append({"start": _T0 + 3600 * h, "sum": d})
    return c_rows, d_rows


def test_measure_rte_skips_non_contiguous_hours():
    """Finding 25 (gap): hour 50 (a 2.0 charge hour) missing → its two
    pairs are dropped: C = 516.6 - 4.0 = 512.6 over 502 h, standby 50.2 →
    378 / 462.4 = 0.8175 → 0.817. (Counting the 2-h gap as one hour gives
    378 / (516.6 - 50.3) = 0.811.)"""
    rte, _ = rm.measure_rte(*_rte_rows(2.0, 3.0, drop_hour=50))
    assert rte == 0.817


def test_measure_rte_fail_closed_low_charge():
    """Finding 25 (min charged): charge 0.4, discharge 0.5 → per day C =
    4.8 + 0.6 = 5.4, D = 3.0; 21 d: C 113.4 - standby 50.4 = 63.0 < 100 →
    None (the ratio itself, 63/63 = 1.0, would pass the band)."""
    assert rm.measure_rte(*_rte_rows(0.4, 0.5))[0] is None


def test_measure_rte_fail_closed_above_sanity_band():
    """Finding 25 (band): discharge 5.0 → D 630, denom 466.2 → 1.351 ≥ 1.2
    → None."""
    assert rm.measure_rte(*_rte_rows(2.0, 5.0))[0] is None


# ===========================================================================
# DTG-UNREACHABLE-FALSE-PAGE-1: hold the HIGH "not responding" page while the
# switch is unreadable, its last real reading was OFF and URA did not arm it
# today. Writes, the latch and healthy() are unchanged.
# ===========================================================================

_PAGE = ("Battery export schedule not responding", "high")
_OFF = (False, None, "x")


async def _tick(r, desired=_OFF):
    return await r.reconcile(_JUL15_1700, desired, observation_mode=False,
                             in_summer_peak=True)


@pytest.mark.asyncio
async def test_dtg_unreadable_after_off_holds_page_writes_unchanged():
    hass = _RHass(sw="off", land=False)
    r, notes = _rec(hass)
    await _tick(r)                                  # last real reading: OFF
    assert hass.calls == []
    hass._st[_SW].state = "unavailable"
    outs = [await _tick(r) for _ in range(6)]
    assert notes == []
    # same retry writes as before the change: one turn_off per tick
    assert hass.calls == [("switch", "turn_off", {"entity_id": _SW})] * 6
    assert r.healthy(_DAY) is False
    assert r._mismatch_ticks == 6
    assert [o.get("page_held", False) for o in outs] == [
        False, False, True, True, True, True]
    # back to OFF: no page, latch stays for the day
    hass._st[_SW].state = "off"
    out = await _tick(r)
    assert notes == []
    assert "page_held" not in out
    assert r.healthy(_DAY) is False


@pytest.mark.asyncio
async def test_dtg_held_page_fires_same_day_when_switch_reads_on():
    hass = _RHass(sw="off", land=False)
    r, notes = _rec(hass)
    await _tick(r)
    hass._st[_SW].state = "unavailable"
    for _ in range(3):
        await _tick(r)
    assert notes == []
    hass._st[_SW].state = "on"                       # OFF does not land
    await _tick(r)
    await _tick(r)
    assert notes == [_PAGE]


@pytest.mark.asyncio
async def test_dtg_unreadable_after_on_reading_pages_at_three():
    hass = _RHass(sw="on", land=False)
    r, notes = _rec(hass)
    await _tick(r)                                   # reads ON (write fails)
    hass._st[_SW].state = "unavailable"
    await _tick(r)
    assert notes == []
    await _tick(r)                                   # 3rd failure
    assert notes == [_PAGE]


@pytest.mark.asyncio
async def test_dtg_unreadable_since_start_pages_at_three():
    hass = _RHass(sw="unavailable", land=False)
    r, notes = _rec(hass)
    for _ in range(2):
        await _tick(r)
    assert notes == []
    await _tick(r)
    assert notes == [_PAGE]


@pytest.mark.asyncio
async def test_dtg_unreadable_after_ura_arm_today_pages_at_three():
    hass = _RHass(sw="off", land=False)
    r, notes = _rec(hass)
    await _tick(r)
    r.armed_day = _DAY                               # URA armed it today
    hass._st[_SW].state = "unavailable"
    for _ in range(2):
        await _tick(r)
    assert notes == []
    await _tick(r)
    assert notes == [_PAGE]


@pytest.mark.asyncio
async def test_dtg_unreadable_want_on_low_page_unchanged():
    """The ON write raises (cloud gone), so URA never armed today: the low
    page still goes out at 3 (the hold is for OFF only)."""
    hass = _FailHass(("switch", "turn_on"), sw="off", land=False)
    hass._st[_DAYS[2]].state = "on"     # today's day switch already armed
    r, notes = _rec(hass)
    await _tick(r)
    hass._st[_SW].state = "unavailable"
    outs = [await _tick(r, (True, 22, "e")) for _ in range(3)]
    # reached the final ON write site (not the arm-prep page)
    assert [o["action"] for o in outs] == ["turn_on"] * 3
    assert r.armed_day is None
    assert notes == [("Battery export schedule not responding", "low")]


@pytest.mark.asyncio
@pytest.mark.parametrize("next_day", [False, True])
async def test_dtg_unreadable_after_raised_on_attempt_pages(next_day):
    """Review A MEDIUM: the ON write raises but may have landed (armed_day
    stays unset); the cloud then drops. The stale OFF reading must not hold
    the HIGH page, same day or past midnight."""
    hass = _RHass(sw="off", land=False)
    r, notes = _rec(hass)
    real = hass.services.async_call

    async def _raise_on(domain, service, data, blocking=False):
        await real(domain, service, data, blocking=blocking)
        if service == "turn_on" and data["entity_id"] == _SW:
            raise RuntimeError("400")
    hass.services.async_call = _raise_on
    wd = _JUL15_1700.weekday()
    hass._st[_DAYS[wd]].state = "on"
    hass._st[_LIM].state = "22"
    await r.reconcile(_JUL15_1700, (True, 22, "e"), observation_mode=False,
                      in_summer_peak=True)
    assert ("switch", "turn_on", {"entity_id": _SW}) in hass.calls
    assert r.armed_day is None and notes == []
    hass._st[_SW].state = "unavailable"
    t = _JUL15_1700 + timedelta(hours=8 if next_day else 4)
    for _ in range(3):
        await r.reconcile(t, (False, None, "x"), observation_mode=False,
                          in_summer_peak=False)
    assert notes == [("Battery export schedule not responding", "high")]


@pytest.mark.asyncio
async def test_dtg_page_sent_today_not_repeated_after_hold():
    hass = _RHass(sw="on", land=False)
    r, notes = _rec(hass)
    for _ in range(3):
        await _tick(r)                               # ON, OFF never lands
    assert notes == [_PAGE]
    hass._st[_SW].state = "off"
    await _tick(r)                                   # last reading OFF
    hass._st[_SW].state = "unavailable"
    for _ in range(4):
        out = await _tick(r)
        assert "page_held" not in out                # latch already paged
    assert notes == [_PAGE]
    hass._st[_SW].state = "on"
    await _tick(r)
    assert notes == [_PAGE]
