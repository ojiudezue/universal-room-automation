"""Summer Peak Export zero-fire trip-wire (fire-check rule, 2026-12-05).

Driven through the REAL ``EnergyCoordinator._dtg_reconcile_tick`` (the
call-site anchor) with the real TOURateEngine; dt_util.now is patched per
tick. Oracles are hand-counted day sequences, not derived from the code.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

import test_ec_strategy_revision_b2  # noqa: F401  (bootstrap stubs)
from custom_components.universal_room_automation.const import DOMAIN
from custom_components.universal_room_automation.domain_coordinators.energy import (
    EnergyCoordinator,
)
from custom_components.universal_room_automation.domain_coordinators.energy_tou import (
    TOURateEngine,
)
from homeassistant.util import dt as dt_util

_KEY = "export_zero_fire_streak"


class _DB:
    def __init__(self, store):
        self.store = store
        self.writes = 0

    async def save_energy_state(self, k, v):
        self.writes += 1
        self.store[k] = v

    async def restore_energy_state(self, k):
        return self.store.get(k)


def _ec(store=None, enabled=True):
    c = EnergyCoordinator.__new__(EnergyCoordinator)
    c._tou = TOURateEngine()
    c._battery = SimpleNamespace(
        _peak_export_enabled=enabled, _tick_export_reason="wear_gate",
        _dtg_configured=False, _dtg_leg_healthy=False,
    )
    c._dtg = SimpleNamespace(configured=False, healthy=lambda d: False,
                             armed_day=None)
    c._export_load_shed_tripwire = lambda now, cap: None
    nm = []

    async def _nm(**kw):
        nm.append(kw)
    c._send_nm_alert = _nm
    db = _DB({} if store is None else store)

    def _task(coro):
        # run the NM coroutine to completion synchronously
        try:
            coro.send(None)
        except StopIteration:
            pass
    c.hass = SimpleNamespace(data={DOMAIN: {"database": db}},
                             async_create_task=_task)
    return c, nm, db


def _dt_bindings():
    """Every distinct dt object the tick can read the clock from.

    ``_dtg_reconcile_tick`` does a function-local
    ``from homeassistant.util import dt``, resolved at CALL time. In suite
    order, other files' stub harnesses replace ``homeassistant.util.dt`` at
    collection, so this file's module-level ``dt_util`` can be a different
    object from the one the tick reads (TEST-ORDER-LEAK-EC-EXPORT-EGRESS-1).
    Patch both, plus any module-level binding in the energy modules, deduped
    by id().
    """
    import sys
    from homeassistant.util import dt as _live

    cands = [dt_util, _live]
    for name in (
        "custom_components.universal_room_automation.domain_coordinators.energy",
        "custom_components.universal_room_automation.domain_coordinators.energy_tou",
    ):
        mod = sys.modules.get(name)
        if mod is not None and hasattr(mod, "dt_util"):
            cands.append(mod.dt_util)
    seen, out = set(), []
    for o in cands:
        if id(o) not in seen:
            seen.add(id(o))
            out.append(o)
    return out


async def _tick(c, monkeypatch, when, reason="not_planned"):
    for _d in _dt_bindings():
        monkeypatch.setattr(_d, "now", lambda: when)
    c._dtg_tick_capture = (False, None, reason)
    await c._dtg_reconcile_tick()


async def _day(c, monkeypatch, d: date, armed=False, reason="not_planned"):
    """One summer day: two peak ticks (17:00, 18:00), a post-peak tick, and
    the next day's 00:30 tick, which closes the day (days close only after
    the local date moves on, review M1)."""
    for h in (17, 18):
        if armed and h == 18:
            c._dtg.armed_day = d
        await _tick(c, monkeypatch, datetime(d.year, d.month, d.day, h), reason)
    await _tick(c, monkeypatch, datetime(d.year, d.month, d.day, 21), reason)
    n = d + timedelta(days=1)
    await _tick(c, monkeypatch, datetime(n.year, n.month, n.day, 0, 30), reason)


_D0 = date(2026, 7, 1)


@pytest.mark.asyncio
async def test_seven_missed_days_one_nm_with_dominant_reason(monkeypatch):
    c, nm, db = _ec()
    for i in range(6):
        await _day(c, monkeypatch, _D0 + timedelta(days=i))
    assert nm == []
    # day 7: one tick says inclement, but wear_gate dominates the streak
    await _day(c, monkeypatch, _D0 + timedelta(days=6), reason="inclement")
    assert len(nm) == 1
    assert nm[0]["severity"] == "medium"
    assert "7 days" in nm[0]["title"]
    assert "wear_gate" in nm[0]["message"]
    for i in range(7, 10):          # streak continues: no re-page
        await _day(c, monkeypatch, _D0 + timedelta(days=i))
    assert len(nm) == 1
    assert c._battery._export_zero_fire_streak == 10
    assert c._battery._export_zero_fire_reason == "wear_gate"
    assert db.writes == 10           # one write per closed day


@pytest.mark.asyncio
async def test_dominant_reason_uses_dtg_reason_when_planned(monkeypatch):
    c, nm, _ = _ec()
    for i in range(7):
        await _day(c, monkeypatch, _D0 + timedelta(days=i), reason="at_stop_level")
    assert "at_stop_level" in nm[0]["message"]


@pytest.mark.asyncio
async def test_armed_day_resets_streak_and_rearms_nm(monkeypatch):
    c, nm, _ = _ec()
    for i in range(6):
        await _day(c, monkeypatch, _D0 + timedelta(days=i))
    await _day(c, monkeypatch, _D0 + timedelta(days=6), armed=True)
    assert nm == []
    assert c._battery._export_zero_fire_streak == 0
    for i in range(7, 13):
        await _day(c, monkeypatch, _D0 + timedelta(days=i))
    assert nm == []
    await _day(c, monkeypatch, _D0 + timedelta(days=13))
    assert len(nm) == 1


@pytest.mark.asyncio
async def test_rearm_after_notify(monkeypatch):
    c, nm, _ = _ec()
    for i in range(7):
        await _day(c, monkeypatch, _D0 + timedelta(days=i))
    await _day(c, monkeypatch, _D0 + timedelta(days=7), armed=True)
    for i in range(8, 15):
        await _day(c, monkeypatch, _D0 + timedelta(days=i))
    assert len(nm) == 2


@pytest.mark.asyncio
async def test_days_without_peak_tick_neither_count_nor_reset(monkeypatch):
    c, nm, _ = _ec()
    for i in range(6):
        await _day(c, monkeypatch, _D0 + timedelta(days=i))
    # HA up only off-peak for two days (09:00 ticks)
    for i in (6, 7):
        d = _D0 + timedelta(days=i)
        await _tick(c, monkeypatch, datetime(d.year, d.month, d.day, 9))
    assert c._battery._export_zero_fire_streak == 6
    await _day(c, monkeypatch, _D0 + timedelta(days=8))
    assert len(nm) == 1


@pytest.mark.asyncio
async def test_pending_day_closed_on_later_day_after_downtime(monkeypatch):
    c, nm, _ = _ec()
    d = _D0
    await _tick(c, monkeypatch, datetime(d.year, d.month, d.day, 17))
    # HA down after peak; next tick is next day's morning
    await _tick(c, monkeypatch, datetime(d.year, d.month, d.day + 1, 9))
    assert c._battery._export_zero_fire_streak == 1


@pytest.mark.asyncio
async def test_winter_inert(monkeypatch):
    c, nm, db = _ec()
    for i in range(10):
        d = date(2026, 1, 5) + timedelta(days=i)
        for h in (7, 8, 17, 18, 21):
            await _tick(c, monkeypatch, datetime(d.year, d.month, d.day, h))
    assert nm == []
    assert db.writes == 0
    assert db.store == {}
    assert "_export_zf" not in c.__dict__


@pytest.mark.asyncio
async def test_feature_off_inert(monkeypatch):
    c, nm, db = _ec(enabled=False)
    for i in range(10):
        await _day(c, monkeypatch, _D0 + timedelta(days=i))
    assert nm == []
    assert db.writes == 0
    assert db.store == {}


@pytest.mark.asyncio
async def test_restart_mid_streak_preserves_count(monkeypatch):
    store = {}
    c, nm, _ = _ec(store)
    for i in range(4):
        await _day(c, monkeypatch, _D0 + timedelta(days=i))
    saved = json.loads(store[_KEY])
    assert saved["streak"] == 4
    assert saved["last_closed"] == "2026-07-04"
    c2, nm2, _ = _ec(store)           # restart
    for i in range(4, 7):
        await _day(c2, monkeypatch, _D0 + timedelta(days=i))
    assert len(nm2) == 1
    assert c2._battery._export_zero_fire_streak == 7


@pytest.mark.asyncio
async def test_restart_after_notify_does_not_repage(monkeypatch):
    store = {}
    c, nm, _ = _ec(store)
    for i in range(7):
        await _day(c, monkeypatch, _D0 + timedelta(days=i))
    assert len(nm) == 1
    c2, nm2, _ = _ec(store)
    await _day(c2, monkeypatch, _D0 + timedelta(days=7))
    assert nm2 == []


def test_attributes_expose_streak():
    from test_ec_strategy_revision_b2 import _summer
    strat, _ = _summer()
    strat._export_zero_fire_streak = 3
    strat._export_zero_fire_reason = "wear_gate"
    strat.determine_mode("off_peak", "summer", now=datetime(2026, 7, 15, 9))
    attrs = strat.get_status()
    assert attrs["peak_export_zero_fire_days"] == 3
    assert attrs["peak_export_zero_fire_reason"] == "wear_gate"


@pytest.mark.asyncio
async def test_split_peak_same_day_counts_once(monkeypatch):
    """A rate plan with two peak windows in one day: the day is closed after
    the first and must not be reopened (counted twice) by the second."""
    c, nm, _ = _ec()
    await _day(c, monkeypatch, _D0)
    assert c._battery._export_zero_fire_streak == 1
    late = datetime(2026, 7, 1, 22)
    await c._export_zero_fire_tripwire(late, (False, None, "not_planned"), True)
    await c._export_zero_fire_tripwire(late.replace(hour=23), (False, None, "x"), False)
    assert c._battery._export_zero_fire_streak == 1


@pytest.mark.asyncio
async def test_pending_day_closed_when_next_tick_is_next_days_peak(monkeypatch):
    """HA down from D 17:30 to D+1 17:00: D is closed as missed on the first
    D+1 peak tick, then D+1 opens."""
    c, nm, _ = _ec()
    await _tick(c, monkeypatch, datetime(2026, 7, 1, 17))
    await _tick(c, monkeypatch, datetime(2026, 7, 2, 17))
    assert c._battery._export_zero_fire_streak == 1
    assert c._export_zf["pending"] == date(2026, 7, 2)


@pytest.mark.asyncio
async def test_arm_seen_during_day_counts_even_if_armed_day_moves_before_close(monkeypatch):
    """Review M1: the arm is latched when seen. If ``armed_day`` has already
    moved on by the close tick (downtime past midnight, or a later window),
    the day still counts as armed."""
    c, nm, _ = _ec()
    for i in range(6):
        await _day(c, monkeypatch, _D0 + timedelta(days=i))
    d = _D0 + timedelta(days=6)
    await _tick(c, monkeypatch, datetime(d.year, d.month, d.day, 17))
    c._dtg.armed_day = d
    await _tick(c, monkeypatch, datetime(d.year, d.month, d.day, 18))
    c._dtg.armed_day = d + timedelta(days=1)      # overwritten before close
    n = d + timedelta(days=1)
    await _tick(c, monkeypatch, datetime(n.year, n.month, n.day, 0, 30))
    assert nm == []
    assert c._battery._export_zero_fire_streak == 0


@pytest.mark.asyncio
async def test_stale_streak_resets_after_season_gap(monkeypatch):
    """Review L1: a streak and its sent-NM latch do not carry across a gap
    longer than EXPORT_ZERO_FIRE_STALE_DAYS (30)."""
    c, nm, _ = _ec()
    for i in range(7):
        await _day(c, monkeypatch, _D0 + timedelta(days=i))
    assert len(nm) == 1
    later = _D0 + timedelta(days=60)
    await _day(c, monkeypatch, later)
    assert c._battery._export_zero_fire_streak == 1
    for i in range(1, 7):
        await _day(c, monkeypatch, later + timedelta(days=i))
    assert len(nm) == 2          # latch was reset by the gap, so it pages again
