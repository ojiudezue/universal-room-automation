"""I-5 non-regression replay for EC strategy revision build 1 (R1 + R2).

PLANNING_ec_energy_strategy_revision.md REV 2 F11 / §11c:
  (a) per season, the revised strategy's grid cost on the same inputs is not
      higher than the current strategy's;
  (b) nights with min SOC <= 15% do not increase in winter or shoulder (the
      disclosed summer allowance is R3b's, which build 1 does not ship).
  (c) EV-ready-by: anchored separately in test_ec_strategy_revision_b1.py
      (`test_ev_release_immediate_when_r1_preserving`).

Drives the REAL BatteryStrategy + REAL TOURateEngine every 15 min over one
replay week per season (committed fixture quality/tests/fixtures/
ec_strategy_b1_replay_weeks.json: Envoy recorder hourly true load and solar;
winter synthesized from Nov 2026 per plan §2). "Current" = both build-1
kill switches OFF (byte-identical to today); "revised" = both ON, with the
R2 window forecast produced by the REAL `window_net_load_forecast` over the
14 fixture days before each replay night.

Physics (deliberately simple, identical for both arms): 40 kWh, sqrt(0.9)
split losses, 15 kW grid charge while the decision commands
charge_from_grid, otherwise the battery serves net load down to the
commanded reserve and absorbs surplus; cost = import x (rate + 0.0425
delivery) - export x rate at the engine's import rate, minus the terminal
stored energy valued at its off-peak rebuy cost.
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from _energy_bootstrap import bootstrap_energy_imports

bootstrap_energy_imports()

from conftest import MockHass  # noqa: E402

from custom_components.universal_room_automation.domain_coordinators.energy_battery import (  # noqa: E402
    BatteryStrategy,
)
from custom_components.universal_room_automation.domain_coordinators.energy_tou import (  # noqa: E402
    TOURateEngine,
)
from custom_components.universal_room_automation.domain_coordinators.energy_forecast_tomorrow import (  # noqa: E402
    window_net_load_forecast,
)
from ec_phalanx_entities import (  # noqa: E402
    phalanx_battery_entities,
    PHALANX_CHARGE_FROM_GRID_ENTITY,
    PHALANX_GRID_ENABLED_ENTITY,
    PHALANX_RESERVE_SOC_ENTITY,
    PHALANX_SOLCAST_REMAINING_ENTITY,
    PHALANX_SOLCAST_TODAY_ENTITY,
    PHALANX_SOLCAST_TOMORROW_ENTITY,
    PHALANX_STORAGE_MODE_ENTITY,
    PHALANX_WEATHER_ENTITY,
)

_FIX = Path(__file__).parent / "fixtures" / "ec_strategy_b1_replay_weeks.json"
_SOC = "sensor.test_b1r_battery_soc"
_CAP = "sensor.test_b1r_battery_capacity"
_CAP_KWH = 40.0
_ETA_D = math.sqrt(0.9)
_GRID_KW = 15.0
_DELIVERY = 0.0425
_DT_H = 0.25
# Terminal stored energy is credited at what it would cost to rebuy it
# (off-peak $0.0435 + delivery $0.0425, plan §1), AC side. Without this a
# preserve on the last replay night reads as pure cost (horizon truncation).
_TERMINAL_VALUE = 0.0435 + 0.0425


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    """Naive local wall clock; deep helpers read dt_util.now() (scoped)."""
    from homeassistant.util import dt as dt_util

    state = {"now": datetime(2026, 1, 1)}
    monkeypatch.setattr(dt_util, "as_local", lambda d: d, raising=False)
    monkeypatch.setattr(dt_util, "now", lambda *a, **k: state["now"], raising=False)
    monkeypatch.setattr(dt_util, "utcnow", lambda *a, **k: state["now"], raising=False)
    yield state


def _series(days):
    load, solar = {}, {}
    for d in days:
        dd = date.fromisoformat(d["date"])
        for h, (lk, sk) in enumerate(d["hours"]):
            t = datetime(dd.year, dd.month, dd.day, h)
            load[t] = lk
            solar[t] = sk
    return load, solar


def _daily_solar(solar, d: date) -> float:
    return sum(solar.get(datetime(d.year, d.month, d.day, h), 0.0) for h in range(24))


def _run(days, revised: bool, clock, r1: bool | None = None, r2: bool | None = None):
    load, solar = _series(days)
    first = date.fromisoformat(days[0]["date"])
    start = datetime(first.year, first.month, first.day) + timedelta(days=14)
    end = start + timedelta(days=7)
    hass = MockHass()
    hass.set_state(_CAP, "40", attributes={"unit_of_measurement": "kWh"})
    hass.set_state(PHALANX_STORAGE_MODE_ENTITY, "self_consumption")
    hass.set_state(PHALANX_GRID_ENABLED_ENTITY, "on")
    hass.set_state(PHALANX_WEATHER_ENTITY, "sunny")
    strat = BatteryStrategy(
        hass,
        reserve_soc=10,
        entity_config=phalanx_battery_entities() | {
            "battery_soc": _SOC, "battery_capacity": _CAP,
        },
        solar_classification_mode="automatic",
        offpeak_drain_targets={
            "excellent": 10, "good": 15, "moderate": 20, "poor": 30,
            "very_poor": 30, "unknown": 40,
        },
        arbitrage_enabled=True,
        peak_buffer_target=90,
        arbitrage_charge_lead_time_min=150,
        arbitrage_grid_import_guard_enabled=False,
        tou_engine=TOURateEngine(),
    )
    strat._inclement_config_override = {}
    strat._buffer_need_enabled = revised if r2 is None else r2
    strat._prepeak_preserve_enabled = revised if r1 is None else r1
    tou = TOURateEngine()

    e = 0.5 * _CAP_KWH
    reserve, cfg = 10, False
    cost = 0.0
    night_min: dict[date, float] = {}
    last_period = None
    t = start
    while t < end:
        clock["now"] = t
        hr = t.replace(minute=0)
        soc = e / _CAP_KWH * 100.0
        d = t.date()
        hass.set_state(_SOC, f"{soc:.2f}")
        hass.set_state(PHALANX_RESERVE_SOC_ENTITY, str(reserve))
        hass.set_state(PHALANX_CHARGE_FROM_GRID_ENTITY, "on" if cfg else "off")
        hass.set_state(PHALANX_SOLCAST_TODAY_ENTITY, f"{_daily_solar(solar, d):.1f}")
        hass.set_state(
            PHALANX_SOLCAST_TOMORROW_ENTITY,
            f"{_daily_solar(solar, d + timedelta(days=1)):.1f}",
        )
        rem = sum(
            solar.get(datetime(d.year, d.month, d.day, h), 0.0)
            for h in range(t.hour, 24)
        )
        hass.set_state(PHALANX_SOLCAST_REMAINING_ENTITY, f"{rem:.1f}")
        if strat._buffer_need_enabled:
            win = strat.buffer_need_window(t, "off_peak")
            if win is not None:
                s, en, season = win
                rows = []
                for back in range(1, 15):
                    dd = s.date() - timedelta(days=back)
                    for h in range(s.hour, en.hour):
                        tt = datetime(dd.year, dd.month, dd.day, h)
                        if tt in load:
                            net = load[tt] - solar[tt]
                            for q in range(4):
                                rows.append((
                                    (tt + timedelta(minutes=15 * q)).isoformat(),
                                    max(net, 0.0), max(-net, 0.0), 50.0, _DT_H,
                                ))
                kwh, n = window_net_load_forecast(
                    rows, start_hour=s.hour, end_hour=en.hour, today=s.date(),
                    days=14, min_days=3, capacity_kwh=_CAP_KWH, rte=0.9,
                )
                strat.set_window_net_load_forecast(
                    (season, s.hour, en.hour), kwh, n, t,
                )
        period = tou.get_current_period(t)
        trans = "off_peak" if (period == "off_peak" and last_period not in (None, "off_peak")) else None
        last_period = period
        r = strat.determine_mode(period, tou.get_season(t), now=t,
                                 tou_transition_into=trans, ev_load_w=0.0)
        for a in r.get("actions", []):
            if a.get("service") == "number.set_value":
                reserve = int(a["data"]["value"])
        cfg = bool(r.get("charge_from_grid"))

        net = (load.get(hr, 0.0) - solar.get(hr, 0.0)) * _DT_H
        imp = exp = 0.0
        if cfg:
            gc = min(_GRID_KW * _DT_H, max(0.0, (_CAP_KWH - e) / _ETA_D))
            e += gc * _ETA_D
            imp = gc + max(net, 0.0)
            if net < 0:
                room = max(0.0, (_CAP_KWH - e) / _ETA_D)
                c = min(-net, room)
                e += c * _ETA_D
                exp = -net - c
        elif net >= 0:
            avail = max(0.0, e - reserve / 100.0 * _CAP_KWH) * _ETA_D
            dis = min(net, avail)
            e -= dis / _ETA_D
            imp = net - dis
        else:
            room = max(0.0, (_CAP_KWH - e) / _ETA_D)
            c = min(-net, room)
            e += c * _ETA_D
            exp = -net - c
        rate = tou.get_current_rate(t)
        cost += imp * (rate + _DELIVERY) - exp * rate
        if 0 <= t.hour < 6:
            night_min[d] = min(night_min.get(d, 100.0), e / _CAP_KWH * 100.0)
        t += timedelta(minutes=15)
    low_nights = sum(1 for v in night_min.values() if v <= 15.0)
    cost -= e * _ETA_D * _TERMINAL_VALUE
    return cost, low_nights


_DATA = json.loads(_FIX.read_text())


@pytest.mark.parametrize("season", ["summer", "shoulder", "winter"])
def test_season_cost_not_worse(season, _clock):
    cur_cost, cur_low = _run(_DATA[season], revised=False, clock=_clock)
    rev_cost, rev_low = _run(_DATA[season], revised=True, clock=_clock)
    # I-5(a): revised grid $ <= current (1 cent replay tolerance).
    assert rev_cost <= cur_cost + 0.01, (season, cur_cost, rev_cost)
    # I-5(b): low-SOC nights do not increase (winter/shoulder; build 1 has
    # no summer allowance either — R3b is build 2).
    assert rev_low <= cur_low, (season, cur_low, rev_low)


def test_winter_revised_saves_money(_clock):
    """Discriminating: R1+R2 must actually change the winter outcome (a
    replay where both arms are equal would pass the non-regression test
    with the revision neutered). Measured on the fixture: current $29.42,
    revised $24.86 per week."""
    cur_cost, _ = _run(_DATA["winter"], revised=False, clock=_clock)
    rev_cost, _ = _run(_DATA["winter"], revised=True, clock=_clock)
    assert rev_cost < cur_cost - 0.50, (cur_cost, rev_cost)


def test_winter_each_rule_pays_its_way(_clock):
    """Leave-one-out on the winter week (measured: R1-only $28.63, R2-only
    $25.56, both $24.86): removing R2 costs > $1.00, removing R1 costs
    > $0.25. Neutering either rule's seam turns this RED."""
    both, _ = _run(_DATA["winter"], revised=True, clock=_clock)
    r1_only, _ = _run(_DATA["winter"], revised=False, clock=_clock, r1=True, r2=False)
    r2_only, _ = _run(_DATA["winter"], revised=False, clock=_clock, r1=False, r2=True)
    assert both < r1_only - 1.00, (both, r1_only)
    assert both < r2_only - 0.25, (both, r2_only)
