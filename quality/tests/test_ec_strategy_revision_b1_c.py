"""EC strategy revision b1 — Review C test-authority fix-up (F1-F15).

docs/reviews/code-review/v_ec_strategy_b1_C.md. Each test pins a site the
reviewer's single-line mutation left GREEN. Expected values are
hand-derived literals.
"""
from __future__ import annotations

import asyncio
import sqlite3
import tempfile
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from test_ec_strategy_revision_b1 import (  # noqa: F401  (bootstrap + harness)
    _DEC1_2100,
    _DEC2_0300,
    _WIN_KEY,
    _SOC,
    _hvac_ec,
    _make,
    _push,
    _reserve,
    _row,
    _as_local_identity,
    _pin_arbitrage_rte_090,  # autouse: build-1 oracles derived at RTE 0.90
)
from custom_components.universal_room_automation.domain_coordinators.energy_forecast_tomorrow import (  # noqa: E402
    window_net_load_forecast,
)


def _wnlf(rows, today=date(2026, 12, 2), days=14, start=5, end=9):
    return window_net_load_forecast(
        rows, start_hour=start, end_hour=end, today=today, days=days,
        min_days=3, capacity_kwh=40.0, rte=0.9,
    )


def _three_days(imp=1.0, exp=0.0, socs=(40.0, 40.0, 40.0, 40.0),
                days=(date(2026, 11, 29), date(2026, 11, 30), date(2026, 12, 1))):
    rows = []
    for d in days:
        for i, s in enumerate(socs):
            rows.append(_row(datetime(d.year, d.month, d.day, 5 + i), imp, exp, s))
    return rows


# ---------------------------------------------------------------------------
# F1 — the DAO against the REAL production schema
# ---------------------------------------------------------------------------


def test_window_rows_dao_real_schema_returns_battery_level():
    """F1: `UniversalRoomDatabase.initialize()` runs the production CREATE +
    migrations; rows seeded with sqlite3; the real DAO returns
    (ts, grid_import, solar_export, battery_level, dt_h)."""
    from test_database_resilience import _make_db

    with tempfile.TemporaryDirectory() as tmp:
        db = _make_db(tmp)
        asyncio.new_event_loop().run_until_complete(db.initialize())
        conn = sqlite3.connect(db.db_file)
        t0 = datetime(2026, 12, 1, 11, 0)
        for i, soc in enumerate((50.0, 45.0)):
            conn.execute(
                "INSERT INTO energy_history (timestamp, grid_import, "
                "solar_export, battery_level) VALUES (?,?,?,?)",
                ((t0 + timedelta(minutes=15 * i)).isoformat(), 2.0, 0.5, soc),
            )
        conn.commit()
        conn.close()
        rows = asyncio.new_event_loop().run_until_complete(
            db.get_energy_history_window_rows("2026-12-01T00:00:00"))
    assert len(rows) == 2
    assert rows[0][1:4] == (2.0, 0.5, 50.0)
    assert rows[1][3] == 45.0
    assert rows[0][4] == pytest.approx(0.25)


# ---------------------------------------------------------------------------
# F2 / F3 — switches registered by the REAL setup_entry, default ON
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_new_switches_registered_and_default_on():
    from runtime_harness import build_smoke_hass
    from custom_components.universal_room_automation.switch import (
        async_setup_entry,
    )

    hass = build_smoke_hass(zones_count=3)
    cm_entry = next(
        e for e in hass.config_entries.async_entries()
        if e.title == "coordinator_manager_entry"
    )
    added: list = []
    await async_setup_entry(hass, cm_entry, lambda ents, _u=False: added.extend(ents))
    by_uid = {getattr(e, "_attr_unique_id", None): e for e in added}
    # REV 4 B: R1 + R2 are ONE switch ("Smart Battery Fill"); build 2 adds
    # the R3b "Summer Peak Export" switch, default OFF.
    assert "universal_room_automation_energy_prepeak_preserve" not in by_uid
    for uid, default in (
        ("universal_room_automation_energy_buffer_need", True),
        ("universal_room_automation_energy_peak_export", False),
    ):
        assert uid in by_uid, uid
        ent = by_uid[uid]
        assert ent._default is default
        # No energy coordinator → the switch reports its default.
        ent.hass = SimpleNamespace(data={})
        assert ent.is_on is default


# ---------------------------------------------------------------------------
# F4 / F10 — producer wiring: lookback bound, rate limit, no-window, capacity
# ---------------------------------------------------------------------------


def _ec(strat, rows):
    from custom_components.universal_room_automation.domain_coordinators.energy import (
        EnergyCoordinator,
    )
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = strat
    db = MagicMock()
    db.get_energy_history_window_rows = AsyncMock(return_value=rows)
    ec.hass = MagicMock()
    ec.hass.data = {"universal_room_automation": {"database": db}}
    return ec, db


@pytest.fixture
def _utc_tz(monkeypatch):
    import custom_components.universal_room_automation.domain_coordinators.energy_forecast_tomorrow as eft
    monkeypatch.setattr(eft.dt_util, "get_default_time_zone", lambda: timezone.utc)
    yield


@pytest.mark.asyncio
async def test_refresh_lookback_since_is_14_days(_utc_tz):
    """F4: since = local midnight of (Dec 1 − 14 d) = 2026-11-17T00:00:00."""
    strat, _ = _make()
    ec, db = _ec(strat, _three_days())
    await ec._refresh_buffer_need_forecast(_DEC1_2100)
    db.get_energy_history_window_rows.assert_awaited_once_with("2026-11-17T00:00:00")


@pytest.mark.asyncio
async def test_refresh_rate_limited_per_window(_utc_tz):
    """F10: a second refresh 30 min later for the same window does not hit
    the DB; one 61 min later does."""
    strat, _ = _make()
    ec, db = _ec(strat, _three_days())
    await ec._refresh_buffer_need_forecast(_DEC1_2100)
    await ec._refresh_buffer_need_forecast(_DEC1_2100 + timedelta(minutes=30))
    assert db.get_energy_history_window_rows.await_count == 1
    await ec._refresh_buffer_need_forecast(_DEC1_2100 + timedelta(minutes=61))
    assert db.get_energy_history_window_rows.await_count == 2


@pytest.mark.asyncio
async def test_refresh_skips_unsized_window(_utc_tz):
    """F10: summer → no qualifying window → no DB read, nothing pushed."""
    strat, _ = _make()
    ec, db = _ec(strat, _three_days())
    await ec._refresh_buffer_need_forecast(datetime(2026, 7, 15, 9, 0))
    db.get_energy_history_window_rows.assert_not_awaited()
    assert strat._window_net_forecast is None


@pytest.mark.asyncio
async def test_refresh_capacity_fallback(_utc_tz):
    """F10: capacity entity unknown and no LKG → BATTERY_CAPACITY_KWH (40):
    SOC 50→30 = 8 kWh x 0.9487 + 4 x 1 x 0.25 grid = 8.59 kWh, pushed."""
    strat, hass = _make()
    hass.set_state("sensor.test_b1_battery_capacity", "unknown")
    ec, _ = _ec(strat, _three_days(
        socs=(50.0, 43.0, 36.0, 30.0),
        days=(date(2026, 11, 28), date(2026, 11, 29), date(2026, 11, 30)),
    ))
    await ec._refresh_buffer_need_forecast(_DEC1_2100)
    assert strat._window_net_forecast["kwh"] == pytest.approx(8.5895, abs=1e-3)


# ---------------------------------------------------------------------------
# F5 / F6 — producer arithmetic and day filters
# ---------------------------------------------------------------------------


def test_producer_subtracts_solar_export():
    """F5: 4 rows x (1 import − 0.5 export) x 0.25 h = 0.5 kWh/day."""
    kwh, n = _wnlf(_three_days(imp=1.0, exp=0.5))
    assert (n, kwh) == (3, pytest.approx(0.5))


def test_producer_excludes_today():
    """F6: rows dated `today` are not part of the mean (3 days of 1 kWh +
    today's 10 kW rows → still 1.0)."""
    rows = _three_days()
    for i in range(4):
        rows.append(_row(datetime(2026, 12, 2, 5 + i), 10.0, 0.0, 40.0))
    assert _wnlf(rows) == (pytest.approx(1.0), 3)


def test_producer_excludes_days_before_lookback():
    """F6: with days=2 only Nov 30 and Dec 1 count (n=2 < 3 → None)."""
    assert _wnlf(_three_days(), days=2) == (None, 2)


def test_producer_day_needs_two_soc_rows():
    """F6: a day with a single SOC-bearing row is skipped (n<2)."""
    rows = _three_days()
    rows.append(_row(datetime(2026, 11, 28, 5), 1.0, 0.0, 40.0))
    rows.append(_row(datetime(2026, 11, 28, 6), 1.0, 0.0, None))
    assert _wnlf(rows)[1] == 3


def test_producer_negative_mean_floored_at_zero():
    """F6: net export all window (0 − 2 kW) → mean −2 → 0.0."""
    assert _wnlf(_three_days(imp=0.0, exp=2.0)) == (0.0, 3)


def test_producer_rejects_window_crossing_midnight():
    assert _wnlf(_three_days(), start=9, end=9) == (None, 0)


# ---------------------------------------------------------------------------
# F7 / F8 — degraded inputs never raise
# ---------------------------------------------------------------------------


def test_r1_soc_none_does_not_raise():
    """F7: reachable (envoy up, SOC unresolved). No latch + SOC None → None;
    an existing same-boundary latch keeps its floor."""
    strat, _ = _make()
    _push(strat, _DEC1_2100)
    assert strat._decide_prepeak_preserve(None, _DEC1_2100, 36, "moderate") is None
    strat._decide_prepeak_preserve(60.0, _DEC1_2100, 36, "moderate")
    strat._r1_latch["target"] = 99  # force the re-decide path
    assert strat._decide_prepeak_preserve(None, _DEC1_2100, 36, "moderate") == 36


def test_need_capacity_none_uses_constant():
    """F8: `_battery_capacity_kwh()` None → BATTERY_CAPACITY_KWH 40 → 36."""
    strat, hass = _make()
    hass.set_state("sensor.test_b1_battery_capacity", "unknown")
    _push(strat, _DEC1_2100)
    assert strat._battery_capacity_kwh() is None
    assert strat.effective_peak_buffer_target(_DEC1_2100) == 36


# ---------------------------------------------------------------------------
# F9, F11, F12, F13, F15
# ---------------------------------------------------------------------------


def test_deadband_does_not_leak_across_windows():
    """F9: held need 36 for Dec 2 05:00. Next night (Dec 3 05:00) 8.8 kWh →
    need 38 (|38−36| < 3 but a NEW window) → 38."""
    strat, _ = _make()
    _push(strat, _DEC1_2100)
    assert strat.effective_peak_buffer_target(_DEC1_2100) == 36
    night2 = datetime(2026, 12, 2, 21, 0)
    _push(strat, night2, kwh=8.8)
    assert strat.effective_peak_buffer_target(night2) == 38


def test_r1_decision_requests_state_save():
    """F11: a new latch decision marks the EC state dirty."""
    strat, _ = _make(soc=60)
    _push(strat, _DEC1_2100)
    strat._request_state_save = MagicMock()
    strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    strat._request_state_save.assert_called()


def test_r1_snapshot_roundtrip_keeps_target_and_status():
    """F12: snapshot/restore carry `target`; status shows the floor."""
    strat, _ = _make(soc=60)
    _push(strat, _DEC1_2100)
    strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    snap = strat.get_r1_latch_snapshot()
    assert snap["target"] == 36 and snap["floor"] == 36
    s2, _ = _make()
    s2.restore_r1_latch_snapshot(snap)
    assert s2._r1_latch["target"] == 36
    assert strat.get_status()["prepeak_preserve_floor"] == 36


def test_preheat_gate_never_above_50(monkeypatch):
    """F13: need-sized effective 80 → gate min(50, 75) = 50: SOC 52
    pre-heats (without the clamp the gate would be 75 → normal)."""
    strat, _ = _make(soc=52)
    _push(strat, _DEC1_2100, kwh=21.0)  # 10+1.2*21/37.947*100=76.4 → 77
    strat._prepeak_preserve_enabled = False
    strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert strat._buffer_need_source == "need"
    assert strat._tick_effective_buffer_target == 77
    ec = _hvac_ec(strat, monkeypatch)
    assert ec._preheat_soc_gate() == 50
    ec._update_hvac_constraint("off_peak")
    assert ec._hvac_constraint_mode == "pre_heat"


def test_r1_tick_floor_entry_reset_on_peak_tick():
    """F15: an off-peak R1 tick sets the floor; the next (mid_peak) tick
    entry-resets it so the WAIT-floor display never reads a stale floor."""
    strat, _ = _make(soc=60)
    _push(strat, _DEC1_2100)
    strat.determine_mode("off_peak", "winter", now=_DEC1_2100)
    assert strat._tick_r1_floor == 36
    strat.determine_mode("mid_peak", "winter", now=datetime(2026, 12, 2, 6, 0))
    assert strat._tick_r1_floor is None
