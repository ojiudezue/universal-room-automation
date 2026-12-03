"""EC energy strategy revision — build 1 (R1 + R2 winter pre-dawn + seam).

Plan: docs/planning/PLANNING_ec_energy_strategy_revision.md (REV 3 / REV 2).

Falsifiable invariants under test:
  I-1 (R2) outside the sized window the target is the operator cap; for a
      winter pre-dawn target window with a trusted forecast, every grid-
      charge decision site stops at
      max(min(cap, max(need, drain_floor)), inclement tick floor), never the
      raw cap; forecast missing / stale / < 3 days / other window → cap.
  I-2 (R1) when a grid refill is scheduled before the window, the off-peak
      reserve is never below min(soc_at_latch, target), and is latched (no
      per-tick ratchet / flap).
  I-4 season seam: the branch keys on the TARGET WINDOW's season.

Every expected value is a HAND-DERIVED literal (arithmetic in comments),
never recomputed with production helpers (Bug Class #62). Drives the REAL
`BatteryStrategy` against the REAL `TOURateEngine` (PEC defaults: winter
mid_peak 05-09 / 17-21, shoulder mid_peak 17-21, summer peak 16-20).

Need arithmetic used throughout (reserve 10, capacity 40 kWh, ARBITRAGE_RTE
0.90, sqrt(0.90) = 0.9486833):
  kwh 8,  margin 1.2: 10 + 1.2*8/(0.9486833*40)*100 = 10 + 25.298 = 35.298 → 36
  kwh 8,  margin 1.0: 10 + 21.082 = 31.08 → 32
  kwh 8,  margin 2.0: 10 + 42.164 = 52.16 → 53
  kwh 1,  margin 1.2: 10 + 3.162  = 13.16 → 14
  kwh 50, margin 1.2: 10 + 158.1  → 169 → clamped to cap
"""
from __future__ import annotations

import ast
import asyncio
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from _energy_bootstrap import bootstrap_energy_imports

bootstrap_energy_imports()


@pytest.fixture(autouse=True)
def _pin_arbitrage_rte_090(monkeypatch):
    """Build-1 oracles in this file were hand-derived at ARBITRAGE_RTE 0.90.
    Build 2 moved the constant to the measured 0.85 (AUDIT_ec_battery_rte_
    remeasure.md); the 0.85 arithmetic is pinned by its own literals in
    test_ec_strategy_revision_b2.py::test_need_arithmetic_at_rte_085. Pinned
    deliberately here (not echoed) so these seam tests keep their basis."""
    import sys as _sys
    import importlib as _il
    # number.py binds ARBITRAGE_RTE into a class attribute at import time
    # (BatteryRoundTripEfficiencyNumber._default): import it BEFORE the pin
    # so a first import inside a test here never freezes 0.90 into the
    # class for later files (order robustness, b2 Review C fix-up).
    _il.import_module("custom_components.universal_room_automation.number")
    _pkg = "custom_components.universal_room_automation.domain_coordinators"
    # Both the module objects this file imported at collection time AND the
    # ones currently in sys.modules (another file may have re-imported).
    _eb_names = {BatteryStrategy.__module__, f"{_pkg}.energy_battery"}
    _ebs = [_sys.modules[n] for n in _eb_names if n in _sys.modules]
    # The class this file holds may come from a module object another
    # file's collection-time purge removed from sys.modules: patch its
    # globals directly.
    _g = BatteryStrategy.__init__.__globals__
    monkeypatch.setitem(_g, "ARBITRAGE_RTE", 0.90)
    monkeypatch.setitem(_g, "DEFAULT_ENERGY_BUFFER_NEED_MARGIN", 1.2)
    _ecs = [
        _sys.modules[n.replace("energy_battery", "energy_const")]
        for n in _eb_names
        if n.replace("energy_battery", "energy_const") in _sys.modules
    ]
    for _m in _ebs:
        monkeypatch.setattr(_m, "ARBITRAGE_RTE", 0.90)
        # Margin: oracles derived at 1.2; build 2 moved the default to 1.4
        # (the constructor reads energy_battery's import).
        monkeypatch.setattr(_m, "DEFAULT_ENERGY_BUFFER_NEED_MARGIN", 1.2)
    for _m in _ecs:
        monkeypatch.setattr(_m, "ARBITRAGE_RTE", 0.90)

from conftest import MockHass  # noqa: E402

from custom_components.universal_room_automation.domain_coordinators import (  # noqa: E402
    energy_battery as eb_mod,
)
from custom_components.universal_room_automation.domain_coordinators.energy_battery import (  # noqa: E402
    ARBITRAGE_PHASE_ATTAIN,
    ARBITRAGE_PHASE_CHARGE,
    ARBITRAGE_PHASE_HOLD,
    ARBITRAGE_PHASE_WAIT,
    BatteryStrategy,
    compose_release_floor,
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

_SOC = "sensor.test_b1_battery_soc"
_CAP = "sensor.test_b1_battery_capacity"
_NET = "sensor.test_b1_net_power"
_BPW = "sensor.test_b1_battery_power"
_DRAINS = {
    "excellent": 10, "good": 15, "moderate": 20, "poor": 30,
    "very_poor": 30, "unknown": 40,
}
# Custom thresholds (kWh): >=100 excellent, >=80 good, >=50 moderate,
# >=30 poor, else very_poor.
_THRESH = {"excellent": 100.0, "good": 80.0, "moderate": 50.0, "poor": 30.0}

# Winter: Dec 1 2026 21:00 → next high-rate boundary Dec 2 05:00 (mid_peak).
_DEC1_2100 = datetime(2026, 12, 1, 21, 0)
_DEC2_0300 = datetime(2026, 12, 2, 3, 0)   # inside lead 150 → window open
_WIN_KEY = ("winter", 5, 9)


from homeassistant.util import dt as _dt_util_mod  # noqa: E402

_REAL_AS_LOCAL = _dt_util_mod.as_local


@pytest.fixture(autouse=True)
def _as_local_identity(monkeypatch):
    """Naive datetimes are local wall-clock in these unit tests (scoped)."""
    from homeassistant.util import dt as dt_util

    monkeypatch.setattr(dt_util, "as_local", lambda d: d, raising=False)
    yield


def _make(
    *,
    soc: float | None = 40.0,
    cap: int = 90,
    reserve: int = 10,
    tomorrow_kwh: str = "60",   # moderate (50 <= 60 < 80) → drain 20, gate closed
    today_kwh: str = "60",
    remaining_kwh: str = "0",
    drains: dict | None = None,
    arbitrage: bool = True,
    lead_min: int = 150,
    reserve_entity: str = "99",
    cfg: str = "off",
):
    hass = MockHass()
    if soc is not None:
        hass.set_state(_SOC, str(soc))
    hass.set_state(_CAP, "40", attributes={"unit_of_measurement": "kWh"})
    hass.set_state(PHALANX_STORAGE_MODE_ENTITY, "self_consumption")
    hass.set_state(PHALANX_GRID_ENABLED_ENTITY, "on")
    hass.set_state(PHALANX_CHARGE_FROM_GRID_ENTITY, cfg)
    hass.set_state(PHALANX_RESERVE_SOC_ENTITY, reserve_entity)
    hass.set_state(PHALANX_SOLCAST_TODAY_ENTITY, today_kwh)
    hass.set_state(PHALANX_SOLCAST_TOMORROW_ENTITY, tomorrow_kwh)
    hass.set_state(PHALANX_SOLCAST_REMAINING_ENTITY, remaining_kwh)
    hass.set_state(PHALANX_WEATHER_ENTITY, "sunny")
    strat = BatteryStrategy(
        hass,
        reserve_soc=reserve,
        entity_config=phalanx_battery_entities() | {
            "battery_soc": _SOC, "battery_capacity": _CAP,
            "net_power": _NET, "battery_power": _BPW,
        },
        solar_classification_mode="custom",
        custom_solar_thresholds=dict(_THRESH),
        offpeak_drain_targets=dict(drains if drains is not None else _DRAINS),
        arbitrage_enabled=arbitrage,
        peak_buffer_target=cap,
        arbitrage_charge_lead_time_min=lead_min,
        arbitrage_grid_import_guard_enabled=False,
        tou_engine=TOURateEngine(),
    )
    strat._inclement_config_override = {}  # no NWS → allow_discharge
    return strat, hass


def _push(strat, now, kwh=8.0, days=14, key=_WIN_KEY, age=timedelta(0)):
    strat.set_window_net_load_forecast(key, kwh, days, now - age)


def _reserve(result):
    for a in result.get("actions", []):
        if a.get("service") == "number.set_value":
            return a.get("data", {}).get("value")
    return None


def _cfg_on(result):
    return bool(result.get("charge_from_grid"))


def _seed_rate(strat, now, soc, rate):
    strat._attain_soc_history.clear()
    for steps_back in (2, 1, 0):
        t = now - timedelta(minutes=5 * steps_back)
        strat._record_attain_sample(t, soc - steps_back * rate * 5.0 / 60.0)


# ===========================================================================
# R2 seam — value
# ===========================================================================


def test_buffer_need_winter_predawn():
    """Dec 1 21:00, window Dec 2 05-09, 8 kWh, margin 1.2 → need 36;
    drain floor (moderate) 20 → effective 36 (not the cap 90)."""
    strat, _ = _make()
    _push(strat, _DEC1_2100)
    assert strat.effective_peak_buffer_target(_DEC1_2100) == 36
    assert strat._resolve_buffer_need(_DEC1_2100, "off_peak", 90) == (36, "need", 36)


def test_buffer_need_winter_evening_sized():
    """REV 4 (operator reversed D-1): the winter 17:00 window is need-sized
    too: 8 kWh, margin 1.2, RTE 0.90 (pinned) → 36, same arithmetic as the
    pre-dawn window."""
    strat, _ = _make()
    now = datetime(2026, 12, 2, 10, 0)  # next boundary 17:00 (winter)
    _push(strat, now, key=("winter", 17, 21))
    assert strat.effective_peak_buffer_target(now) == 36


def test_buffer_summer_unchanged():
    strat, _ = _make()
    now = datetime(2026, 7, 15, 9, 0)  # next boundary 14:00 summer mid_peak
    _push(strat, now, key=("summer", 14, 16))
    assert strat.effective_peak_buffer_target(now) == 90


def test_buffer_season_from_target_window_nov30():
    """I-4: Nov 30 (shoulder) 21:00 → Dec 1 05:00 is a WINTER window."""
    strat, _ = _make()
    now = datetime(2026, 11, 30, 21, 0)
    _push(strat, now)
    assert strat.buffer_need_window(now) == (
        datetime(2026, 12, 1, 5, 0), datetime(2026, 12, 1, 9, 0), "winter",
    )
    assert strat.effective_peak_buffer_target(now) == 36


def test_season_gate_alone_excludes_summer(monkeypatch):
    """With the pre-dawn hour gate widened (config extreme), a summer 14:00
    window with a matching forecast is still the cap: the SEASON gate alone
    excludes it (R2 is winter-only, F1)."""
    monkeypatch.setattr(eb_mod, "BUFFER_NEED_PREDAWN_LATEST_START_HOUR", 23)
    strat, _ = _make()
    now = datetime(2026, 7, 15, 9, 0)
    _push(strat, now, key=("summer", 14, 16))
    assert strat.effective_peak_buffer_target(now) == 90


def test_buffer_season_from_target_window_feb28():
    """I-4: Feb 28 (winter) 21:00 → Mar 1 17:00 is a SHOULDER window → cap,
    even with a forecast keyed for exactly that window."""
    strat, _ = _make()
    now = datetime(2027, 2, 28, 21, 0)
    _push(strat, now, key=("shoulder", 17, 21))
    assert strat.buffer_need_window(now) is None
    assert strat.effective_peak_buffer_target(now) == 90


@pytest.mark.parametrize("now", [
    datetime(2026, 11, 1, 9, 0),   # DST end day (shoulder)
    datetime(2026, 3, 8, 9, 0),    # DST start day (shoulder)
])
def test_buffer_dst_days_shoulder_keep_cap(now):
    strat, _ = _make()
    _push(strat, now, key=("shoulder", 17, 21))
    assert strat.effective_peak_buffer_target(now) == 90


@pytest.mark.parametrize("kwh,days,key,age,src", [
    (None, 14, _WIN_KEY, timedelta(0), "forecast_insufficient_history"),
    (8.0, 2, _WIN_KEY, timedelta(0), "forecast_insufficient_history"),
    (8.0, 14, ("winter", 17, 21), timedelta(0), "forecast_other_window"),
    (8.0, 14, _WIN_KEY, timedelta(days=2, seconds=1), "forecast_stale"),
])
def test_buffer_need_forecast_missing_uses_cap(kwh, days, key, age, src):
    strat, _ = _make()
    _push(strat, _DEC1_2100, kwh=kwh, days=days, key=key, age=age)
    assert strat._resolve_buffer_need(_DEC1_2100, "off_peak", 90) == (90, src, None)


def test_buffer_need_no_forecast_at_boot_uses_cap():
    strat, _ = _make()
    assert strat.effective_peak_buffer_target(_DEC1_2100) == 90


def test_buffer_need_forecast_age_boundary():
    """2 days exactly is still trusted; 2 days + 1 s is not (literals)."""
    strat, _ = _make()
    _push(strat, _DEC1_2100, age=timedelta(days=2))
    assert strat.effective_peak_buffer_target(_DEC1_2100) == 36
    _push(strat, _DEC1_2100, age=timedelta(days=2, seconds=1))
    assert strat.effective_peak_buffer_target(_DEC1_2100) == 90


def test_need_clamped_to_drain_floor_very_poor():
    """kwh 1 → need 14 < very_poor drain 30 → effective 30 (F5 lower bound)."""
    strat, _ = _make(tomorrow_kwh="10", today_kwh="10")  # 10 < 30 → very_poor
    _push(strat, _DEC1_2100, kwh=1.0)
    assert strat._resolve_buffer_need(_DEC1_2100, "off_peak", 90) == (30, "need", 14)


def test_need_clamped_to_cap():
    strat, _ = _make()
    _push(strat, _DEC1_2100, kwh=50.0)
    assert strat.effective_peak_buffer_target(_DEC1_2100) == 90


def test_cap_below_drain_floor_cap_wins():
    """Config extreme: cap 25 < drain floor 30 (very_poor) → 25 (never fill
    above the operator cap; the validator flags the inversion)."""
    strat, _ = _make(cap=25, tomorrow_kwh="10", today_kwh="10")
    _push(strat, _DEC1_2100, kwh=8.0)
    assert strat.effective_peak_buffer_target(_DEC1_2100) == 25


def test_floor_above_target_drain_floor_wins_under_cap():
    """Config extreme: drain floor 50 > need 36, cap 90 → 50."""
    drains = dict(_DRAINS, moderate=50, poor=50, very_poor=50)
    strat, _ = _make(drains=drains)
    _push(strat, _DEC1_2100)
    assert strat.effective_peak_buffer_target(_DEC1_2100) == 50


@pytest.mark.parametrize("margin,expected", [(1.0, 32), (2.0, 53)])
def test_need_margin_extremes(margin, expected):
    strat, _ = _make()
    strat._buffer_need_margin = margin
    _push(strat, _DEC1_2100)
    assert strat.effective_peak_buffer_target(_DEC1_2100) == expected


def test_need_target_never_below_inclement_floor():
    strat, _ = _make()
    _push(strat, _DEC1_2100)
    strat._tick_reserve_floor = 50
    assert strat.effective_peak_buffer_target(_DEC1_2100) == 50


def test_buffer_need_switch_off_is_cap():
    strat, _ = _make()
    _push(strat, _DEC1_2100)
    strat._buffer_need_enabled = False
    assert strat._resolve_buffer_need(_DEC1_2100, "off_peak", 90) == (90, "disabled", None)


def test_switch_off_decision_byte_identical_to_no_forecast():
    """OFF = today: the decision dict with the switch OFF + a forecast equals
    the decision with the switch ON and no forecast (today's path)."""
    a, _ = _make(soc=40, tomorrow_kwh="10", today_kwh="10")
    _push(a, _DEC2_0300)
    a._buffer_need_enabled = False
    a._prepeak_preserve_enabled = False
    b, _ = _make(soc=40, tomorrow_kwh="10", today_kwh="10")
    b._prepeak_preserve_enabled = False
    ra = a.determine_mode("off_peak", "winter", now=_DEC2_0300)
    rb = b.determine_mode("off_peak", "winter", now=_DEC2_0300)
    for k in ("mode", "reason", "actions", "charge_from_grid", "arbitrage_phase"):
        assert ra[k] == rb[k], k
    assert _reserve(ra) == 90 and _cfg_on(ra)  # today: very_poor → CHARGE to 90


# ===========================================================================
# R2 seam — one routing test per EFF site (drill: that read → raw cap)
# ===========================================================================


def test_rung_uses_effective_target_winter():
    """`_classify_attain_rung` short-circuits at SOC >= EFFECTIVE (36): the
    rung projection is never computed (raw 90 would compute it)."""
    strat, _ = _make(soc=40, tomorrow_kwh="10", today_kwh="10")
    _push(strat, _DEC1_2100)
    _seed_rate(strat, _DEC1_2100, 40.0, 0.0)
    strat._arb_last_projection_rung0 = None
    assert strat._classify_attain_rung(_DEC1_2100, 40.0, 0.0) == "rung_2"
    assert strat._arb_last_projection_rung0 is None


def test_phase_hold_at_effective_target():
    """Gate open (very_poor), window not yet open: SOC 40 >= 36 → HOLD
    (raw 90 → WAIT)."""
    strat, _ = _make(soc=40, tomorrow_kwh="10", today_kwh="10")
    _push(strat, _DEC1_2100)
    assert strat._get_arbitrage_phase(40.0, _DEC1_2100, "very_poor") == ARBITRAGE_PHASE_HOLD


def test_arb_hold_pins_effective():
    strat, _ = _make(soc=40, tomorrow_kwh="10", today_kwh="10")
    _push(strat, _DEC1_2100)
    r = strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert r["arbitrage_phase"] == ARBITRAGE_PHASE_HOLD
    assert _reserve(r) == 36
    assert not _cfg_on(r)


def test_arb_charge_stops_at_effective():
    """Window open 03:00, very_poor, SOC 20 → CHARGE pinned at 36 (not 90);
    at SOC 36 the next tick HOLDs with no grid charge."""
    strat, hass = _make(soc=20, tomorrow_kwh="10", today_kwh="10")
    _push(strat, _DEC2_0300)
    r = strat.determine_mode("off_peak", "winter", now=_DEC2_0300)
    assert r["arbitrage_phase"] == ARBITRAGE_PHASE_CHARGE
    assert _reserve(r) == 36 and _cfg_on(r)
    t2 = _DEC2_0300 + timedelta(minutes=30)
    hass.set_state(_SOC, "36")
    r2 = strat.determine_mode("off_peak", "winter", now=t2)
    assert r2["arbitrage_phase"] == ARBITRAGE_PHASE_HOLD
    assert not _cfg_on(r2)


def test_attain_entry_effective():
    """Gate closed (moderate), window open, SOC 40 >= 36: attain does NOT
    enter (raw 90 + rate 0 → projection 40 < 90 → grid charge)."""
    strat, _ = _make(soc=40)
    _push(strat, _DEC2_0300)
    strat._prepeak_preserve_enabled = False
    _seed_rate(strat, _DEC2_0300, 40.0, 0.0)
    ok, *_ = strat._should_attain_peak_buffer(40.0, _DEC2_0300, "off_peak")
    assert ok is False
    r = strat.determine_mode("off_peak", "winter", now=_DEC2_0300)
    assert not _cfg_on(r)


def test_attain_pin_effective():
    """Gate closed, window open, SOC 20 → attain enters, reserve pin 36."""
    strat, _ = _make(soc=20)
    _push(strat, _DEC2_0300)
    _seed_rate(strat, _DEC2_0300, 20.0, 0.0)
    r = strat.determine_mode("off_peak", "winter", now=_DEC2_0300)
    assert r["arbitrage_phase"] == ARBITRAGE_PHASE_ATTAIN
    assert _cfg_on(r) and _reserve(r) == 36


def test_attain_hold_effective():
    strat, _ = _make(soc=37)
    _push(strat, _DEC2_0300)
    strat._attain_state = "holding"
    strat._arbitrage_chunk_completed = True
    strat._attain_reboot_recovered = True
    r = strat._get_attainability_hold_decision(
        soc=37.0, now=_DEC2_0300, target_day_class="moderate",
        tomorrow_class="moderate", current_mode="self_consumption",
        season="winter",
    )
    assert _reserve(r) == 36 and not _cfg_on(r)


def test_attain_latch_exit_effective():
    """Latched charging, SOC reaches 37 >= 36 → HOLDING, grid charge off
    (raw 90 → stays charging)."""
    strat, _ = _make(soc=37, cfg="on")
    _push(strat, _DEC2_0300)
    strat._attain_state = "charging"
    strat._attain_reboot_recovered = True
    _seed_rate(strat, _DEC2_0300, 37.0, 10.0)
    r = strat._run_attain_branch(
        soc=37.0, now=_DEC2_0300, tou_period="off_peak",
        target_day_class="moderate", tomorrow_class="moderate",
        current_mode="self_consumption", season="winter",
    )
    assert strat._attain_state == "holding"
    assert not _cfg_on(r) and _reserve(r) == 36


def test_restart_adoption_effective_winter():
    """Boot with CFG ON at 03:00, SOC 40 >= 36 → 'holding' (raw 90 would
    re-arm 'charging' = a winter grid charge after reboot)."""
    strat, _ = _make(soc=40, cfg="on")
    _push(strat, _DEC2_0300)
    assert strat._adopt_attain_state_from_hardware(40.0, _DEC2_0300, "off_peak") == "holding"
    strat2, _ = _make(soc=30, cfg="on")
    _push(strat2, _DEC2_0300)
    assert strat2._adopt_attain_state_from_hardware(30.0, _DEC2_0300, "off_peak") == "charging"


def test_chunk_hold_effective():
    """Completed chunk (non-attain owner), boundary ahead → HOLD at 36."""
    strat, _ = _make(soc=38)
    _push(strat, _DEC2_0300)
    strat._arbitrage_chunk_completed = True
    strat._attain_state = "inactive"
    r = strat.determine_mode("off_peak", "winter", now=_DEC2_0300)
    assert r["arbitrage_phase"] == ARBITRAGE_PHASE_HOLD
    assert _reserve(r) == 36 and not _cfg_on(r)


def test_chunk_hold_attain_owner_effective():
    strat, _ = _make(soc=38)
    _push(strat, _DEC2_0300)
    strat._arbitrage_chunk_completed = True
    strat._attain_state = "holding"
    r = strat.determine_mode("off_peak", "winter", now=_DEC2_0300)
    assert r["arbitrage_phase"] == ARBITRAGE_PHASE_ATTAIN
    assert _reserve(r) == 36


def test_midpeak_continuation_reads_effective_target(monkeypatch):
    """Routing anchor for the summer mid-peak continuation gate. Build 1
    sizes winter only, so the window is widened to summer peak by module
    constants (config extreme): attain 'holding' + SOC 60 >= effective 45
    → the continuation gate is closed → plain summer hold at SOC 60 (raw 90
    → attain HOLD at 45). Build 2 must pin this site to the non-export
    target (REV 2 F3)."""
    monkeypatch.setattr(eb_mod, "BUFFER_NEED_SEASONS", frozenset({"summer"}))
    monkeypatch.setattr(eb_mod, "BUFFER_NEED_PREDAWN_LATEST_START_HOUR", 23)
    now = datetime(2026, 7, 15, 14, 30)
    strat, _ = _make(soc=60)
    # 16-20 peak, 10 kWh: 10 + 1.2*10/37.947*100 = 41.62 → 42; drain floor
    # moderate 20 → 42? Window is next PEAK from mid_peak: summer key 16-20.
    strat.set_window_net_load_forecast(("summer", 16, 20), 10.0, 14, now)
    assert strat.effective_peak_buffer_target(now, "mid_peak") == 42
    strat._attain_state = "holding"
    strat._attain_reboot_recovered = True
    r = strat.determine_mode("mid_peak", "summer", now=now)
    assert _reserve(r) == 60
    assert "holding charge for peak" in r["reason"]


def test_status_exposes_raw_and_effective():
    strat, _ = _make(soc=40, tomorrow_kwh="10", today_kwh="10")
    _push(strat, _DEC1_2100)
    strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    st = strat.get_status()
    assert st["peak_buffer_target"] == 36
    assert st["arbitrage_target"] == 36
    assert st["peak_buffer_target_operator"] == 90
    assert st["window_forecast_source"] == "need"
    assert st["buffer_need_pct"] == 36
    assert "36%" in st["next_action_estimate"]


def test_ladder_validator_reads_cap_not_effective():
    """CAP site (Bug Class #63): the ladder validator checks the OPERATOR
    cap. Cap 25 <= drain poor 30 must warn even when the effective target
    (raised to 50 by an inclement floor) would pass."""
    strat, _ = _make(cap=25, tomorrow_kwh="10", today_kwh="10")
    strat._tick_effective_buffer_target = 50
    assert strat.get_status()["threshold_warning"] is not None


# ===========================================================================
# R1 — no off-peak drain of energy a scheduled refill will replace
# ===========================================================================


def test_no_drain_when_refill_scheduled():
    """Gate closed (moderate), pre-dawn window, SOC 60, target 36, drain 20:
    20 + 0 solar < 36 → refill scheduled → reserve 36 (not 20)."""
    strat, _ = _make(soc=60)
    _push(strat, _DEC1_2100)
    r = strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert _reserve(r) == 36
    assert "pre-peak preserve 36%" in r["reason"]
    assert strat._offpeak_drain_branch_target == 36


def test_drains_when_no_refill_switch_off():
    strat, _ = _make(soc=60)
    _push(strat, _DEC1_2100)
    strat._prepeak_preserve_enabled = False
    r = strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert _reserve(r) == 20


def test_drains_when_no_grid_fill_path():
    """Summer good day (no forecast gate, not a pre-dawn window): drains to
    the good floor 15 even though drain+solar(0) < cap."""
    strat, _ = _make(soc=60, tomorrow_kwh="90", today_kwh="90")
    now = datetime(2026, 7, 15, 9, 0)
    r = strat.determine_mode("off_peak", "summer", now=now)
    assert _reserve(r) == 15


def test_drains_when_drain_floor_meets_target():
    """kwh 1 → effective = drain floor 20 → 20 + 0 < 20 is False → drain."""
    strat, _ = _make(soc=60)
    _push(strat, _DEC1_2100, kwh=1.0)
    r = strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert _reserve(r) == 20


def test_r1_wait_floor_when_charge_scheduled():
    """Gate open (very_poor), window not open: WAIT holds SOC 45 (cap target
    90 shoulder window) instead of draining to 30 before the CHARGE refill."""
    strat, _ = _make(soc=45, tomorrow_kwh="10", today_kwh="10")
    now = datetime(2026, 10, 2, 9, 0)  # shoulder, boundary 17:00, lead 150
    r = strat.determine_mode("off_peak", "shoulder", now=now)
    assert r["arbitrage_phase"] == ARBITRAGE_PHASE_WAIT
    assert _reserve(r) == 45 and not _cfg_on(r)


def test_r1_solar_surplus_cancels_refill():
    """Same poor-day WAIT as above but 200 kWh of solar still to come today:
    drain 30 + solar term >= 90 → no refill scheduled → WAIT drains to 30."""
    strat, _ = _make(soc=45, tomorrow_kwh="10", today_kwh="10",
                     remaining_kwh="200")
    now = datetime(2026, 10, 2, 9, 0)
    r = strat.determine_mode("off_peak", "shoulder", now=now)
    assert r["arbitrage_phase"] == ARBITRAGE_PHASE_WAIT
    assert _reserve(r) == 30


def test_r1_below_drain_floor_parks_at_soc_legacy():
    """SOC 15 < drain 30 at latch: R1 floor 15 adds nothing → legacy park 15."""
    strat, _ = _make(soc=15, tomorrow_kwh="10", today_kwh="10")
    now = datetime(2026, 10, 2, 9, 0)
    r = strat.determine_mode("off_peak", "shoulder", now=now)
    assert _reserve(r) == 15


def test_r1_latch_no_flap_across_projection_flip():
    """Latched at 21:00 (floor 36). At 22:00 SOC drifted to 35 with the same
    target: the latch holds the reserve at 36 (same boundary, no write)."""
    strat, hass = _make(soc=60, reserve_entity="99")
    _push(strat, _DEC1_2100)
    r1 = strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert _reserve(r1) == 36
    hass.set_state(PHALANX_RESERVE_SOC_ENTITY, "36")
    t2 = _DEC1_2100 + timedelta(hours=1)
    _push(strat, t2)
    hass.set_state(_SOC, "35")
    r2 = strat.determine_mode("off_peak", "winter", now=t2)
    assert strat._tick_r1_floor == 36
    assert _reserve(r2) is None        # still 36 on hardware: no write


def test_r1_write_count_per_night_le_2():
    """21:00 → 02:25 every 5 min, SOC drifting 60 → 25 (an exaggerated
    standby drift past the latched floor), reserve entity follows the
    emitted value: at most 2 reserve writes (the latched floor is held, no
    follow-SOC ratchet)."""
    strat, hass = _make(soc=60, lead_min=150)
    _push(strat, _DEC1_2100)
    writes = 0
    t = _DEC1_2100
    soc = 60.0
    while t < datetime(2026, 12, 2, 2, 25):
        hass.set_state(_SOC, str(soc))
        r = strat.determine_mode("off_peak", "winter", now=t)
        v = _reserve(r)
        if v is not None:
            writes += 1
            hass.set_state(PHALANX_RESERVE_SOC_ENTITY, str(v))
        soc = max(25.0, soc - 0.5)
        t += timedelta(minutes=5)
    assert writes <= 2


@pytest.mark.parametrize("soc", [12.0, 20.0, 25.0, 36.0, 37.0, 50.0, 90.0])
@pytest.mark.parametrize("kwh", [1.0, 8.0, 50.0])
def test_r1_reserve_never_below_min_soc_target(soc, kwh):
    """I-2 sweep: refill scheduled → emitted reserve >= min(soc, target)."""
    strat, _ = _make(soc=soc)
    _push(strat, _DEC1_2100, kwh=kwh)
    target = strat.effective_peak_buffer_target(_DEC1_2100)
    r = strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    emitted = _reserve(r)
    assert emitted is not None
    if 20 < target:  # refill scheduled (drain floor 20 + solar 0 < target)
        assert emitted >= min(int(soc), target)


def test_r1_latch_reset_on_chunk_reset_and_attain_start():
    strat, _ = _make(soc=60)
    _push(strat, _DEC1_2100)
    strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert strat._r1_latch is not None
    strat.reset_arbitrage_chunk("test")
    assert strat._r1_latch is None
    strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert strat._r1_latch is not None
    # attain entry clears it
    s2, h2 = _make(soc=20)
    _push(s2, _DEC2_0300)
    s2._r1_latch = {"boundary": None, "floor": 99}
    _seed_rate(s2, _DEC2_0300, 20.0, 0.0)
    r = s2.determine_mode("off_peak", "winter", now=_DEC2_0300)
    assert r["arbitrage_phase"] == ARBITRAGE_PHASE_ATTAIN
    assert s2._r1_latch is None


# ===========================================================================
# EV release anchor (F9): R1's emit flows to compose_release_floor
# ===========================================================================


class _VerifierStub:
    """Same shape as test_ec_daylight_horizon_poor_night_floor._VerifierStub."""

    def __init__(self):
        self.scheduled = []

    async def schedule(self, surface, value, now):
        self.scheduled.append((surface, value))

    async def note_dispatch(self, surface, now=None):
        return None

    async def record_dispatch_failed(self, *a, **k):
        return None


def _fake_ec(strat):
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = strat
    ec._write_verifier = _VerifierStub()
    return ec


@pytest.mark.asyncio
async def test_ev_release_immediate_when_r1_preserving():
    """R1 emits reserve 36 → dispatch tap ledger 36 → compose_release_floor
    (36, True) → a paused EVSE at SOC 36 with the battery idle is released
    (EV draws grid, not the preserved battery). Without R1 the floor is the
    drain target 20 and SOC 36 > 22 keeps it paused."""
    import test_energy_pool_drain  # noqa: F401  (HA stub tree for energy_pool)
    from custom_components.universal_room_automation.domain_coordinators.energy_pool import (
        EVChargerController,
    )
    strat, hass = _make(soc=60)
    _push(strat, _DEC1_2100)
    r = strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    ec = _fake_ec(strat)
    for action in r["actions"]:
        await ec._tap_write_verifier(action, r)
    floor, is_off = compose_release_floor(strat, "off_peak")
    assert (floor, is_off) == (36, True)
    ev_hass = MockHass()
    ev_hass.set_state("switch.garage_a", "off")
    ev_hass.set_state("sensor.garage_a_power_minute_average", "0")
    ev = EVChargerController(ev_hass, evse_config={"garage_a": {
        "switch": "switch.garage_a",
        "power": "sensor.garage_a_power_minute_average",
    }})
    ev._paused_by_battery_drain.add("garage_a")
    actions = ev.determine_battery_drain_actions(
        battery_power_w=+50.0, battery_soc=36.0, soc_threshold=50,
        reserve_soc=floor, solar_replenishing=False, is_offpeak=is_off,
    )
    assert any(a["service"] == "switch.turn_on" for a in actions)


# ===========================================================================
# R2 producer + EC wire-in
# ===========================================================================


def _row(local: datetime, imp: float, exp: float, soc: float | None, dt_h=0.25):
    return (local.isoformat(), imp, exp, soc, dt_h)


def test_window_net_load_forecast_true_net_includes_battery():
    """3 days, window 05-09: grid net 1 kWh/day (4 rows x 1 kW x 0.25 h),
    SOC 50 → 30 on 40 kWh: 8 kWh x sqrt(0.9)=7.5895 → 8.5895/day."""
    today = date(2026, 12, 2)
    rows = []
    for d in (date(2026, 11, 29), date(2026, 11, 30), date(2026, 12, 1)):
        for i, s in enumerate((50.0, 43.0, 36.0, 30.0)):
            rows.append(_row(datetime(d.year, d.month, d.day, 5 + i), 1.0, 0.0, s))
        rows.append(_row(datetime(d.year, d.month, d.day, 12), 9.0, 0.0, 30.0))
    kwh, n = window_net_load_forecast(
        rows, start_hour=5, end_hour=9, today=today, days=14, min_days=3,
        capacity_kwh=40.0, rte=0.9,
    )
    assert n == 3
    assert kwh == pytest.approx(8.5895, abs=1e-3)


def test_window_net_load_forecast_insufficient_days():
    today = date(2026, 12, 2)
    rows = [_row(datetime(2026, 12, 1, 5 + i), 1.0, 0.0, 50.0 - i) for i in range(4)]
    assert window_net_load_forecast(
        rows, start_hour=5, end_hour=9, today=today, days=14, min_days=3,
        capacity_kwh=40.0, rte=0.9,
    ) == (None, 1)


def test_window_net_load_forecast_dst_spring_forward(monkeypatch):
    """America/Chicago: Mar 7 05:00 local = 11:00Z (CST), Mar 8 05:00 local
    = 10:00Z (CDT). UTC rows bucket into the local 05-09 window both days.

    Order-independent (full-suite fix): sibling files patch `dt_util`
    attributes (`as_local` identity, frozen clocks, default tz) at import or
    without restore, so the conversion helpers the producer reads are pinned
    HERE on the module object it actually uses (scoped by monkeypatch)."""
    import zoneinfo
    from datetime import timezone
    import custom_components.universal_room_automation.domain_coordinators.energy_forecast_tomorrow as eft

    tz = zoneinfo.ZoneInfo("America/Chicago")
    du = eft.dt_util
    monkeypatch.setattr(du, "UTC", timezone.utc, raising=False)
    monkeypatch.setattr(du, "parse_datetime",
                        lambda v: datetime.fromisoformat(v), raising=False)
    monkeypatch.setattr(du, "as_local", lambda d: d.astimezone(tz), raising=False)
    if True:
        rows = []
        for day, first_utc_hour in ((6, 11), (7, 11), (8, 10)):
            for i in range(4):
                ts = datetime(2026, 3, day, first_utc_hour + i)  # naive UTC
                rows.append((ts.isoformat(), 2.0, 0.0, 40.0, 0.25))
            # a 04:xx local row must NOT count
            pre = datetime(2026, 3, day, first_utc_hour - 1)
            rows.append((pre.isoformat(), 50.0, 0.0, 40.0, 0.25))
        kwh, n = window_net_load_forecast(
            rows, start_hour=5, end_hour=9, today=date(2026, 3, 9), days=14,
            min_days=3, capacity_kwh=40.0, rte=0.9,
        )
    assert n == 3
    assert kwh == pytest.approx(2.0, abs=1e-9)  # 4 x 2 kW x 0.25 h, SOC flat


@pytest.mark.asyncio
async def test_forecast_tick_pushes_window_forecast():
    """Enclosing-method anchor for the producer wire-in: `_forecast_tick`
    → `_refresh_buffer_need_forecast` → battery forecast (key + kWh)."""
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    strat, _ = _make()
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = strat
    rows = []
    for d in (date(2026, 11, 28), date(2026, 11, 29), date(2026, 11, 30)):
        for i, s in enumerate((50.0, 43.0, 36.0, 30.0)):
            rows.append(_row(datetime(d.year, d.month, d.day, 5 + i), 1.0, 0.0, s))
    db = MagicMock()
    db.get_energy_history_window_rows = AsyncMock(return_value=rows)
    hass = MagicMock()
    hass.data = {"universal_room_automation": {"database": db}}
    ec.hass = hass
    ec._set_predictor_shadow_temp = AsyncMock()
    ec._async_refresh_tomorrow_forecast = AsyncMock()
    await ec._forecast_tick(_DEC1_2100)
    fc = strat._window_net_forecast
    assert fc is not None and fc["key"] == _WIN_KEY and fc["days"] == 3
    assert fc["kwh"] == pytest.approx(8.5895, abs=1e-3)
    # need = 10 + 1.2*8.5895/37.947*100 = 37.16 → 38
    assert strat.effective_peak_buffer_target(_DEC1_2100) == 38


# ===========================================================================
# HVAC pre-heat gate (D-4)
# ===========================================================================


def _hvac_ec(strat, monkeypatch):
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    import homeassistant.helpers.dispatcher as disp
    monkeypatch.setattr(disp, "async_dispatcher_send", lambda *a, **k: None, raising=False)
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = strat
    ec.hass = MagicMock()
    ec._tou = MagicMock()
    ec._tou.get_season.return_value = "winter"
    ec._tou.peak_ahead_before_offpeak.return_value = False
    ec._cached_forecast_high = None
    ec._cached_forecast_low = 20.0
    ec._preheat_temp_threshold = 40.0
    ec._load_shedding_enabled = False
    ec._load_shedding_active_level = 0
    ec._constraint_shed_offset = 4.0
    ec._constraint_coast_offset = 2.0
    ec._constraint_preheat_offset = 2.0
    ec._hvac_constraint_mode = "normal"
    ec._hvac_constraint_offset = 0.0
    ec._hvac_constraint_reason = ""
    ec._last_published_constraint = None
    ec._record_decision = MagicMock()
    ec._build_energy_constraint = MagicMock(return_value=None)
    return ec


@pytest.mark.parametrize("soc,mode", [(31, "normal"), (32, "pre_heat"), (40, "pre_heat")])
def test_preheat_gate_tracks_effective_target(soc, mode, monkeypatch):
    """Effective 36 → gate min(50, 36 - 5) = 31: SOC 32 pre-heats (legacy
    `> 50` would not); SOC 31 does not (strict)."""
    strat, hass = _make(soc=soc)
    _push(strat, _DEC1_2100)
    strat._prepeak_preserve_enabled = False
    strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert strat._tick_effective_buffer_target == 36
    ec = _hvac_ec(strat, monkeypatch)
    ec._update_hvac_constraint("off_peak")
    assert ec._hvac_constraint_mode == mode


def test_preheat_gate_legacy_when_switch_off(monkeypatch):
    """Switch OFF → exactly the legacy `soc > 50`, even with an operator cap
    of 40 (cap - 5 = 35 would otherwise let SOC 40 pre-heat)."""
    strat, _ = _make(soc=40, cap=40)
    _push(strat, _DEC1_2100)
    strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert strat._buffer_need_source == "need"
    # operator flips the switch OFF between ticks: the stale "need" stamp
    # must not keep the lowered gate.
    strat._buffer_need_enabled = False
    ec = _hvac_ec(strat, monkeypatch)
    assert ec._preheat_soc_gate() == 50
    ec._update_hvac_constraint("off_peak")
    assert ec._hvac_constraint_mode == "normal"


# ===========================================================================
# Knob plumbing
# ===========================================================================


@pytest.mark.parametrize("value,expected", [
    (0.5, 1.0), (1.0, 1.0), (1.35, 1.35), (2.0, 2.0), (3.0, 2.0),
    # Build 2: the shipped default moved 1.2 -> 1.4 (operator 2026-12-02).
    ("junk", 1.4), (None, 1.4),
])
def test_buffer_need_margin_setter_clamps(value, expected):
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    strat, _ = _make()
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = strat
    ec.set_buffer_need_margin(value)
    assert strat._buffer_need_margin == pytest.approx(expected)


def test_kill_switch_properties_route_to_battery():
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    strat, _ = _make()
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = strat
    strat._r1_latch = {"boundary": None, "floor": 40}
    setattr(ec, "buffer_need_enabled", False)
    setattr(ec, "prepeak_preserve_enabled", False)
    assert strat._buffer_need_enabled is False
    assert strat._prepeak_preserve_enabled is False
    assert strat._r1_latch is None
    assert getattr(ec, "buffer_need_enabled") is False


def _ec_with_manager(strat):
    from types import SimpleNamespace
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = strat
    hass = SimpleNamespace(data={"universal_room_automation": {
        "coordinator_manager": SimpleNamespace(coordinators={"energy": ec}),
    }})
    return ec, hass


@pytest.mark.asyncio
@pytest.mark.parametrize("cls_name,flag", [
    ("ECBufferNeedSwitch", "_buffer_need_enabled"),
    # REV 4 B: the ONE merged switch drives BOTH flags.
    ("ECBufferNeedSwitch", "_prepeak_preserve_enabled"),
])
async def test_ec_switch_entities_drive_battery_flags(cls_name, flag):
    """Entity-level anchor: the two factory switches' turn_off/turn_on land
    on the BatteryStrategy flag through the EC properties."""
    from custom_components.universal_room_automation import switch as sw
    strat, _ = _make()
    _, hass = _ec_with_manager(strat)
    cls = getattr(sw, cls_name)
    ent = cls.__new__(cls)
    ent.hass = hass
    ent._default = True
    ent._deferred_restore = False
    ent.async_write_ha_state = MagicMock()
    assert ent.is_on is True
    await ent.async_turn_off()
    assert getattr(strat, flag) is False and ent.is_on is False
    await ent.async_turn_on()
    assert getattr(strat, flag) is True


@pytest.mark.asyncio
async def test_buffer_need_margin_number_pushes_to_battery():
    from types import SimpleNamespace
    from custom_components.universal_room_automation import number as nm
    strat, _ = _make()
    _, hass = _ec_with_manager(strat)
    hass.config_entries = MagicMock()
    ent = nm.BufferNeedMarginNumber.__new__(nm.BufferNeedMarginNumber)
    ent.hass = hass
    ent._entry = SimpleNamespace(options={}, data={})
    ent._value = 1.2
    ent.async_write_ha_state = MagicMock()
    await ent.async_set_native_value(1.6)
    assert strat._buffer_need_margin == pytest.approx(1.6)
    hass.config_entries.async_update_entry.assert_called_once()
    assert hass.config_entries.async_update_entry.call_args.kwargs["options"][
        "energy_buffer_need_margin"] == pytest.approx(1.6)


# ===========================================================================
# Seam lint — raw `_peak_buffer_target` reads only in the allowlist
# ===========================================================================

_DC = Path(__file__).resolve().parents[2] / (
    "custom_components/universal_room_automation/domain_coordinators"
)
_ALLOW = {
    # energy_battery.py: the seam itself + display fallback + validator (CAP)
    ("energy_battery.py", "effective_peak_buffer_target"),
    ("energy_battery.py", "peak_buffer_target_operator"),
    ("energy_battery.py", "_stamp_effective_buffer_target"),
    ("energy_battery.py", "_display_buffer_target"),
    ("energy_battery.py", "get_status"),
    # Build 2 REV 4 A: the export-day GRID cap is the operator CAP by design.
    ("energy_battery.py", "_export_grid_cap"),
    # energy.py: CAP by design (validators, Number round-trip)
    ("energy.py", "_check_threshold_ladder"),
    ("energy.py", "arbitrage_target"),
    ("energy.py", "peak_buffer_target"),
}


def test_raw_peak_buffer_reads_only_in_allowlist():
    """Structure lint (same pattern as the HVAC funnel lints): a NEW raw
    LOAD of `_peak_buffer_target` outside the allowlist is a Bug Class #53
    site that skips the R2 seam. Behaviour is pinned by the routing tests
    above; this only stops a new site from being added silently."""
    found = set()
    for fname in ("energy_battery.py", "energy.py"):
        tree = ast.parse((_DC / fname).read_text())
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(fn):
                if (
                    isinstance(node, ast.Attribute)
                    and node.attr == "_peak_buffer_target"
                    and isinstance(node.ctx, ast.Load)
                ):
                    found.add((fname, fn.name))
    assert found <= _ALLOW, sorted(found - _ALLOW)


# ===========================================================================
# Review fix-up (A / B / D)
# ===========================================================================


def test_tick_floor_never_lifts_target_above_cap():
    """D-HIGH-1: cap 40, partial-hold floor 50, winter 01:00, need 33
    (kwh 6.3: 10 + 1.2*6.3/37.947*100 = 29.92 → 30 ... use drain 30 → 30;
    the floor must not lift the target to 50): effective 40 (the cap), SOC
    42 → attain refused, arbitrage phase HOLD (no grid buy)."""
    strat, _ = _make(soc=42, cap=40, tomorrow_kwh="10", today_kwh="10")
    now = datetime(2026, 12, 2, 1, 0)
    _push(strat, now, kwh=6.3)
    strat._tick_reserve_floor = 50
    assert strat.effective_peak_buffer_target(now) == 40
    ok, *_ = strat._should_attain_peak_buffer(42.0, now, "off_peak")
    assert ok is False
    assert strat._get_arbitrage_phase(42.0, now, "very_poor") == ARBITRAGE_PHASE_HOLD


@pytest.mark.asyncio
async def test_restart_first_tick_uses_primed_forecast(monkeypatch):
    """B-M1 / D-LOW-1: async_setup primes the window forecast BEFORE the
    timer; the first tick after a 02:00 winter restart (holding at 37, CFG
    off) does not re-enter attain toward 90 and writes no reserve 90."""
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    now = datetime(2026, 12, 2, 2, 45)  # charge window (lead 150) open
    # need 38 (forecast 8.59 kWh); SOC 39 already meets it.
    strat, hass = _make(soc=39, reserve_entity="38")
    _seed_rate(strat, now, 39.0, 0.0)
    rows = []
    for d in (date(2026, 11, 29), date(2026, 11, 30), date(2026, 12, 1)):
        for i in range(4):  # 1 kWh/h x 4 h = 4 kWh net... + SOC 50→ 30 = 7.59
            rows.append(_row(datetime(d.year, d.month, d.day, 5 + i), 1.0, 0.0,
                             (50.0, 43.0, 36.0, 30.0)[i]))
    db = MagicMock()
    db.get_energy_history_window_rows = AsyncMock(return_value=rows)
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = strat
    ec.hass = MagicMock()
    ec.hass.data = {"universal_room_automation": {"database": db}}
    await ec._prime_buffer_need_forecast(now)
    # 1 kWh grid + 8 x 0.9487 = 8.59 kWh → need 38 (see forecast test)
    r = strat.determine_mode("off_peak", "winter", now=now)
    assert not _cfg_on(r)
    assert _reserve(r) != 90


def test_r1_latch_survives_restart_without_ratchet():
    """D-LOW-2: latch persisted with its boundary; after a restart with SOC
    lifted to 55 the restored latch keeps the floor at 30 (never re-latched
    to 55)."""
    strat, _ = _make(soc=30, tomorrow_kwh="10", today_kwh="10")
    now = datetime(2026, 10, 2, 9, 0)  # shoulder, very_poor gate, cap target
    strat.determine_mode("off_peak", "shoulder", now=now)
    snap = strat.get_r1_latch_snapshot()
    assert snap["floor"] == 30
    s2, h2 = _make(soc=55, tomorrow_kwh="10", today_kwh="10")
    s2.restore_r1_latch_snapshot(snap)
    later = datetime(2026, 10, 2, 13, 0)
    s2.determine_mode("off_peak", "shoulder", now=later)
    assert s2._tick_r1_floor == 30


def test_r1_redecides_when_target_changes():
    """A-L1 / D-LOW-3: latched at target 36 (floor 36). The forecast drops
    to 4 kWh → target 23 (10 + 1.2*4/37.947*100 = 22.65 → 23): the latch is
    re-decided and the floor falls to 23 (never above the prior 36)."""
    strat, hass = _make(soc=60)
    _push(strat, _DEC1_2100)
    strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert strat._tick_r1_floor == 36
    t2 = _DEC1_2100 + timedelta(hours=1)
    _push(strat, t2, kwh=4.0)
    hass.set_state(_SOC, "58")
    r = strat.determine_mode("off_peak", "winter", now=t2)
    assert strat._tick_r1_floor == 23
    assert _reserve(r) == 23


@pytest.mark.parametrize("kwh2,expected", [
    (8.8, 36),   # 10 + 1.2*8.8/37.947*100 = 37.83 → 38: |38-36| < 3 → held 36
    (9.5, 41),   # 40.04 → 41: |41-36| >= 3 → moves
])
def test_need_deadband_mid_window(kwh2, expected):
    """D-LOW-4: a forecast refresh moving the need < 3 points within the
    same target window keeps the held need (no extra reserve write)."""
    strat, _ = _make()
    _push(strat, _DEC2_0300)
    assert strat.effective_peak_buffer_target(_DEC2_0300) == 36
    t2 = _DEC2_0300 + timedelta(minutes=30)
    _push(strat, t2, kwh=kwh2)
    assert strat.effective_peak_buffer_target(t2) == expected


def test_preheat_gate_legacy_when_not_need_sized(monkeypatch):
    """A-L4 / B-L1: switch ON but the window is not need-sized (cap source),
    operator cap 40: gate stays the legacy 50 (develop: SOC 46 → normal)."""
    strat, _ = _make(soc=46, cap=40)
    now = datetime(2026, 12, 2, 10, 0)  # winter, next window 17:00, no forecast
    strat._prepeak_preserve_enabled = False
    strat.determine_mode("off_peak", "winter", now=now)
    assert strat._buffer_need_source == "forecast_missing"
    ec = _hvac_ec(strat, monkeypatch)
    assert ec._preheat_soc_gate() == 50
    ec._update_hvac_constraint("off_peak")
    assert ec._hvac_constraint_mode == "normal"


def test_display_stamp_updates_on_peak_ticks():
    """B-L2 / A-L5: a cap change shows on the status during a mid_peak tick
    (stamp written every sighted tick, not only off_peak)."""
    strat, _ = _make(soc=60)
    strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert strat.get_status()["peak_buffer_target"] == 90
    strat._peak_buffer_target = 70
    strat.determine_mode("mid_peak", "winter", now=datetime(2026, 12, 2, 6, 0))
    assert strat.get_status()["peak_buffer_target"] == 70


@pytest.mark.asyncio
async def test_r1_latch_persists_through_real_save_restore():
    """D-LOW-2 wire-in: the latch rides the REAL `_save_evse_state` /
    `_restore_evse_state` key loop (`ec_r1_preserve_latch`)."""
    from test_ec_degraded_data_p1 import _KV, _persist_shell
    strat, hass = _make(soc=30, tomorrow_kwh="10", today_kwh="10")
    strat.determine_mode("off_peak", "shoulder", now=datetime(2026, 10, 2, 9, 0))
    kv = _KV()
    hass.data["universal_room_automation"] = {"database": kv}
    await _persist_shell(hass, strat)._save_evse_state()
    assert "ec_r1_preserve_latch" in kv.rows
    s2, h2 = _make(soc=55, tomorrow_kwh="10", today_kwh="10")
    h2.data["universal_room_automation"] = {"database": kv}
    await _persist_shell(h2, s2)._restore_evse_state()
    assert s2._r1_latch is not None and s2._r1_latch["floor"] == 30
    assert s2._r1_latch["boundary"] == datetime(2026, 10, 2, 17, 0)


def test_r1_redecide_never_raises_floor():
    """FIX-3 (I-2 through a same-boundary re-decide): latched floor 36 at
    target 36 (SOC 60). The target rises to 48 (kwh 12: 10 + 1.2*12/37.947
    *100 = 47.95 → 48) with SOC 58: re-decided floor min(58, 48) = 48 is
    capped at the prior 36 (no ratchet)."""
    strat, hass = _make(soc=60)
    _push(strat, _DEC1_2100)
    strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert strat._tick_r1_floor == 36
    t2 = _DEC1_2100 + timedelta(hours=1)
    _push(strat, t2, kwh=12.0)
    hass.set_state(_SOC, "58")
    strat.determine_mode("off_peak", "winter", now=t2)
    assert strat._r1_latch["target"] == 48
    assert strat._tick_r1_floor == 36
