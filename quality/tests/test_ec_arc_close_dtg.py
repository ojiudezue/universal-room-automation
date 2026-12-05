"""v5.108.49 EC arc-close hotfix: DTG G2 (stray armed schedule notice in
the hands-off branch) and G3 (a raised write that landed is not a failure).

Audit: docs/planning/AUDIT_ec_energy_strategy_supersession_and_consumers.md
rows G2/G3. Drives the REAL DtgReconciler.reconcile (the enclosing method of
every changed site); oracles are hand-stated literals.
"""
from __future__ import annotations

from datetime import datetime

import pytest

from test_ec_strategy_revision_b2 import (  # noqa: F401 (bootstrap + harness)
    _DAY,
    _DAYS,
    _JUL15_1700,
    _LIM,
    _SEL,
    _SW,
    _FailHass,
    _RHass,
    _rec,
)

_STRAY = ("Battery export schedule armed outside URA", "medium")
_NEXT_DAY_1700 = datetime(2026, 7, 16, 17, 0)


async def _off(r, now=_JUL15_1700, *, peak=True):
    return await r.reconcile(now, (False, None, "x"), observation_mode=False,
                             in_summer_peak=peak, feature_enabled=False)


# ---------------------------------------------------------------- G2 ------
@pytest.mark.asyncio
async def test_g2_stray_armed_one_notice_per_day_and_no_write():
    hass = _RHass(sw="on")
    r, notes = _rec(hass)
    out = await _off(r)
    assert out == {"action": "hands_off", "stray_armed": True}
    await _off(r)
    await _off(r, peak=False)
    assert notes == [_STRAY]
    assert hass.calls == []
    await _off(r, _NEXT_DAY_1700)
    assert notes == [_STRAY, _STRAY]
    assert hass.calls == []


@pytest.mark.asyncio
async def test_g2_switch_off_no_notice():
    hass = _RHass(sw="off")
    r, notes = _rec(hass)
    out = await _off(r)
    assert out == {"action": "hands_off"}
    assert notes == [] and hass.calls == []


@pytest.mark.asyncio
async def test_g2_switch_unknown_no_notice():
    hass = _RHass(sw="unavailable")
    r, notes = _rec(hass)
    assert await _off(r) == {"action": "hands_off"}
    assert notes == []


@pytest.mark.asyncio
async def test_g2_feature_on_unchanged_outside_peak_alert_and_off_write():
    """Feature ON: the pre-existing path (high 'outside peak' alert + OFF
    write), never the stray notice."""
    hass = _RHass(sw="on")
    r, notes = _rec(hass)
    await r.reconcile(_JUL15_1700, (False, None, "x"), observation_mode=False,
                      in_summer_peak=False, feature_enabled=True)
    assert notes == [("Battery export schedule armed outside peak", "high")]
    assert hass.calls == [("switch", "turn_off", {"entity_id": _SW})]


@pytest.mark.asyncio
async def test_g2_ura_armed_today_still_turns_off_no_stray():
    hass = _RHass(sw="on")
    r, notes = _rec(hass)
    r.armed_day = _DAY
    await _off(r)
    assert hass.calls == [("switch", "turn_off", {"entity_id": _SW})]
    assert _STRAY not in notes


# ---------------------------------------------------------------- G3 ------
class _LandThenRaise(_RHass):
    """The write lands (state updated) and the service call then raises,
    as the vendor integration's HTTP 400 did in B0."""

    def __init__(self, raise_on, **kw):
        super().__init__(**kw)
        self.raise_on = raise_on

    async def _call(self, domain, service, data, blocking=False):
        await super()._call(domain, service, data, blocking)
        if domain == "select" and "select" in self.land_domains:
            self._st[data["entity_id"]].state = data["option"]
        if (domain, service) in self.raise_on:
            raise RuntimeError("400")

    land_domains: tuple = ()


@pytest.mark.asyncio
async def test_g3_turn_on_raised_but_landed_counts_ok_and_arms_day():
    hass = _LandThenRaise({("switch", "turn_on")}, sw="off")
    hass._st[_DAYS[2]].state = "on"   # isolate the arm write
    r, notes = _rec(hass)
    out = await r.reconcile(_JUL15_1700, (True, 22, "e"),
                            observation_mode=False, in_summer_peak=True)
    assert out["action"] == "turn_on" and out["ok"] is True
    assert r.armed_day == _DAY
    assert r._mismatch_ticks == 0
    assert hass._st[_SW].state == "on"


@pytest.mark.asyncio
async def test_g3_turn_off_raised_but_landed_no_mismatch_three_ticks():
    """Three raised-but-landed OFF ticks never latch unhealthy."""
    hass = _LandThenRaise({("switch", "turn_off")}, sw="on")
    r, notes = _rec(hass)
    for _ in range(3):
        hass._st[_SW].state = "on"
        out = await r.reconcile(_JUL15_1700, (False, None, "x"),
                                observation_mode=False, in_summer_peak=True)
        assert out["ok"] is True
    assert r._mismatch_ticks == 0
    assert r.healthy(_DAY) is True
    assert notes == []


@pytest.mark.asyncio
async def test_g3_turn_on_raised_and_not_landed_still_fails():
    hass = _FailHass(("switch", "turn_on"), sw="off")
    hass._st[_DAYS[2]].state = "on"   # Wednesday already armed: only _SW
    r, _ = _rec(hass)
    out = await r.reconcile(_JUL15_1700, (True, 22, "e"),
                            observation_mode=False, in_summer_peak=True)
    assert out["ok"] is False
    assert r.armed_day is None
    assert r._mismatch_ticks == 1


@pytest.mark.asyncio
async def test_g3_select_and_number_raised_but_landed_arm():
    """Select + limit writes raise after landing → prep accepted, limit
    recorded, switch armed in the same tick."""
    hass = _LandThenRaise({("select", "select_option"), ("number", "set_value")},
                          sw="off")
    hass.land_domains = ("select",)
    r, _ = _rec(hass)
    await r.reconcile(_JUL15_1700, (True, 22, "e"),
                      observation_mode=False, in_summer_peak=True)
    assert r._last_limit_written == 22
    assert hass.calls[-1] == ("switch", "turn_on", {"entity_id": _SW})
    assert r.armed_day == _DAY


@pytest.mark.asyncio
async def test_g3_select_raised_not_landed_blocks_arm():
    hass = _LandThenRaise({("select", "select_option")}, sw="off")
    r, _ = _rec(hass)   # select state stays "0" (never the requested option)
    await r.reconcile(_JUL15_1700, (True, 22, "e"),
                      observation_mode=False, in_summer_peak=True)
    assert ("switch", "turn_on", {"entity_id": _SW}) not in hass.calls
    assert r._mismatch_ticks == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("live,accepted", [
    ("21.5", True),    # 22 - 0.5: inside tolerance
    ("22.4", True),
    ("21.4", False),   # 22 - 0.6: outside
    ("x", False),
])
async def test_g3_number_landed_tolerance(live, accepted):
    hass = _FailHass(("number", "set_value"), sw="off")
    r, _ = _rec(hass)
    hass._st[_LIM].state = live
    ok = await r._call("number", "set_value", {"entity_id": _LIM, "value": 22})
    assert ok is accepted


@pytest.mark.asyncio
async def test_g3_lagged_landing_adopts_armed_day_next_tick_and_off_is_expected():
    """Review B M1: the ON raises and HA still reads off (lag), then reads on
    a tick later. URA must adopt armed_day on that confirming tick, so the
    peak-end OFF is expected (no false 'armed outside peak' HIGH) and a
    feature-off mid-window still disarms (not hands-off)."""
    hass = _FailHass(("switch", "turn_on"), sw="off")
    hass._st[_DAYS[2]].state = "on"
    r, notes = _rec(hass)
    out = await r.reconcile(_JUL15_1700, (True, 22, "e"),
                            observation_mode=False, in_summer_peak=True)
    assert out["ok"] is False and r.armed_day is None
    hass._st[_SW].state = "on"          # the vendor write lands, late
    out = await r.reconcile(_JUL15_1700, (True, 22, "e"),
                            observation_mode=False, in_summer_peak=True)
    assert out["action"] == "none"
    assert r.armed_day == _DAY
    # operator turns Summer Peak Export OFF mid-window: URA still disarms
    hass.calls.clear()
    out = await r.reconcile(_JUL15_1700, (False, None, "x"),
                            observation_mode=False, in_summer_peak=True,
                            feature_enabled=False)
    assert out["action"] == "turn_off"
    assert ("switch", "turn_off", {"entity_id": _SW}) in hass.calls
    assert not any(n[0] == "Battery export schedule armed outside peak" for n in notes)
