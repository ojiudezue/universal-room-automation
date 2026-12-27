"""v5.109.19 (Enphase write resilience) fix-up round 3 — restart page memory.

Review: docs/reviews/code-review/v5.109.18_ec_write_resilience_round2_D.md.
Ported from the framing-D repros (scratch test_d2r_repro*.py), asserting the
CORRECT behaviour. Same harness as test_ec_write_resilience.py: REAL `_result`,
REAL `_execute_service_action` gate + tap, REAL WriteVerifier, frozen clock.

Invariant I3: every real failure pages exactly once per episode and gets a
correct close notice, across a restart; restored page memory is settled at ONE
point (`_settle_restored_page`) before any episode for the surface opens.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from _reserve_governor_harness import _settle, clock  # noqa: F401
from test_ec_write_resilience import (  # noqa: F401
    CFG, RES, anomalies, at, cfg_calls, ep, make, pages, reg, refresh,
    set_cloud_cfg, sh, strategy_tick, sweep,
)
from test_ec_write_resilience import CLOUD_CFG
from test_ec_write_resilience_fixup2 import _critical_stuck_on_then_restart

RESOLVED = "Charge from grid write resolved"


def _titles(c):
    return [(p["severity"], p["title"]) for p in pages(c)]


def _restore_reserve_page(wv, clock, *, value=48, pair=None):
    rec = {
        "value": value, "first_page": "critical", "escalated": False,
        "closed": False, "reason": "restart", "episode_id": "e1",
        "at": clock.t.isoformat(), "closed_at": clock.t.isoformat(),
    }
    if pair is not None:
        rec["nudge_pair"] = list(pair)
    wv.restore_records_from_persist(
        json.loads(json.dumps({"_episode_pages": {RES: rec}})),
    )


# ===========================================================================
# D3-HIGH-1 — a restart never closes a CFG page on the cloud switch alone
# ===========================================================================
@pytest.mark.asyncio
async def test_restart_cfg_never_landed_cloud_on_is_not_resolved(
    sh, clock, monkeypatch,
):
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (0.1, 2.4, 0.0)            # battery NOT charging
    for t in range(0, 2101, 300):
        at(c, clock, t)
        await strategy_tick(c, s, clock, True)
        if t == 0:
            set_cloud_cfg(c, clock, "on", at=clock.t + timedelta(seconds=5))
    assert _titles(c) == [("high", "Charge from grid not applied")]
    payload = json.loads(json.dumps(c._write_verifier.dump_records_for_persist()))
    at(c, clock, 2400)
    c2, s2 = make(clock, monkeypatch, soc=30, cmd=48, local=48)
    c2._write_verifier.restore_records_from_persist(payload)
    c2.power = (0.1, 2.4, 0.0)
    set_cloud_cfg(c2, clock, "on")
    await sweep(c2, clock)
    for t in range(2700, 5500, 300):
        at(c2, clock, t)
        await strategy_tick(c2, s2, clock, True)
    # Cloud reads ON, battery never charges: no "resolved", no second page.
    assert _titles(c2) == []
    e = ep(c2)
    assert e is not None and e.value is True and e.first_page == "high"
    assert not e.close_sent
    # The battery then charges: exactly one landed close for the episode.
    c2.power = (16.1, 18.5, 0.0)
    for t in range(5700, 7000, 300):
        at(c2, clock, t)
        await strategy_tick(c2, s2, clock, True)
    ps = pages(c2)
    assert [(p["severity"], p["title"], p.get("quiet", False)) for p in ps] == [
        ("high", RESOLVED, True)]
    assert "landed" in ps[0]["message"]
    assert CFG not in c2._write_verifier._page_memory()


# ===========================================================================
# D3-MED-1 — long downtime + tick before sweep: adopt, never a second page
# ===========================================================================
@pytest.mark.asyncio
async def test_restart_long_downtime_tick_first_adopts_no_second_page(
    sh, clock, monkeypatch,
):
    c, s = sh(soc=30, cmd=48, local=48, period="peak")
    c2, s2 = await _critical_stuck_on_then_restart(c, s, clock, monkeypatch)
    c2.power = (16.0, 18.4, 0.0)
    for t in range(6000, 6000 + 2401, 300):     # ~1 h after the dump
        at(c2, clock, t)
        set_cloud_cfg(c2, clock, "on", at=clock.t)
        await strategy_tick(c2, s2, clock, False)
        set_cloud_cfg(c2, clock, "on", at=clock.t + timedelta(seconds=2))
    assert _titles(c2) == []
    e = ep(c2)
    assert e is not None and e.value is False and e.first_page == "critical"


@pytest.mark.asyncio
async def test_restart_evidence_open_first_same_value_adopts(
    sh, clock, monkeypatch,
):
    """Evidence path (`_episode_note_evidence`) opening first also adopts."""
    c, s = sh(soc=30, cmd=48, local=48, period="peak")
    c2, s2 = await _critical_stuck_on_then_restart(c, s, clock, monkeypatch)
    at(c2, clock, 6000)
    s2._last_charge_from_grid_command = False
    wv = c2._write_verifier
    await wv._episode_note_evidence(CFG, "reverted", clock.t)
    await _settle()
    e = ep(c2)
    assert e is not None and e.first_page == "critical"
    assert _titles(c2) == []


# ===========================================================================
# D3-MED-2 — a different-value open first sends the old page's close
# ===========================================================================
@pytest.mark.asyncio
async def test_restart_different_value_dispatch_first_closes_old_page(
    sh, clock, monkeypatch,
):
    c, s = sh(soc=30, cmd=48, local=48, period="peak")
    c2, s2 = await _critical_stuck_on_then_restart(c, s, clock, monkeypatch)
    c2.power = (0.1, 2.4, 0.0)
    set_cloud_cfg(c2, clock, "off")
    await strategy_tick(c2, s2, clock, True, period="off_peak")
    c2.power = (16.1, 18.5, 0.0)
    set_cloud_cfg(c2, clock, "on")
    for t in range(2700, 4000, 300):
        at(c2, clock, t)
        await strategy_tick(c2, s2, clock, True, period="off_peak")
    ps = pages(c2)
    assert [(p["severity"], p["title"], p.get("quiet", False)) for p in ps] == [
        ("critical", RESOLVED, True)]
    assert "no longer needed" in ps[0]["message"]
    assert "turn_on" in cfg_calls(c2)
    mem = c2._write_verifier._page_memory().get(CFG)
    assert mem is None or mem.get("reason") != "restart"


@pytest.mark.asyncio
async def test_restart_different_value_evidence_first_closes_old_page(
    sh, clock, monkeypatch,
):
    c, s = sh(soc=30, cmd=48, local=48, period="peak")
    c2, s2 = await _critical_stuck_on_then_restart(c, s, clock, monkeypatch)
    at(c2, clock, 2500)
    s2._last_charge_from_grid_command = True     # ledger: URA now wants ON
    await c2._write_verifier._episode_note_evidence(CFG, "reverted", clock.t)
    await _settle()
    ps = pages(c2)
    assert [(p["severity"], p["title"]) for p in ps][:1] == [
        ("critical", RESOLVED)]
    assert "no longer needed" in ps[0]["message"]
    assert ep(c2) is not None and ep(c2).value is True


# ===========================================================================
# D3-MED-3 — nudge partner ledger after restart is the same desire
# ===========================================================================
@pytest.mark.asyncio
async def test_restart_reserve_nudge_partner_ledger_adopts(sh, clock):
    c, s = sh(soc=30, cmd=48, local=30)
    wv = c._write_verifier
    _restore_reserve_page(wv, clock, value=48)
    s._last_reserve_level = 49          # _nudge_value(48) at step 1
    s._reserve_last_nudge_pair = None   # memory-only on the battery
    at(c, clock, 60)
    await sweep(c, clock)
    assert pages(c) == []
    e = ep(c, RES)
    assert e is not None and e.first_page == "critical"
    await wv._maybe_fire_nm(RES, "t", "m", alert_type="pending_write_standdown")
    await _settle()
    assert [p for p in pages(c) if "not applied" in p["title"]] == []


@pytest.mark.asyncio
async def test_restart_reserve_persisted_pair_round_trips_and_decides(
    sh, clock,
):
    """The pair stored with the page is used: (48,49) known, ledger 47 is a
    different desire (no longer needed), even though 47/48 are nudge-distance."""
    c, s = sh(soc=30, cmd=48, local=30)
    wv = c._write_verifier
    s._reserve_last_nudge_pair = (48, 49)
    await wv._open_episode(RES, 48, clock.t, s)
    wv._write_episodes[RES].first_page = "critical"
    wv._write_episodes[RES].first_page_at = clock.t
    payload = json.loads(json.dumps(wv.dump_records_for_persist()))
    assert payload["_episode_pages"][RES]["nudge_pair"] == [48, 49]
    c2, s2 = sh(soc=30, cmd=47, local=30)
    wv2 = c2._write_verifier
    wv2.restore_records_from_persist(payload)
    assert tuple(wv2._page_memory()[RES]["nudge_pair"]) == (48, 49)
    s2._reserve_last_nudge_pair = None
    at(c2, clock, 60)
    await sweep(c2, clock)
    ps = pages(c2)
    assert [(p["severity"], p["title"]) for p in ps] == [
        ("critical", "Battery reserve write resolved")]
    assert "no longer needed" in ps[0]["message"]
    # Settled at the restored record itself (its own episode id), not by
    # adopting and then superseding a new episode.
    assert payload["_episode_pages"][RES]["episode_id"] in ps[0]["message"]


# ===========================================================================
# LOWs — teardown generation; per-call close ownership
# ===========================================================================
@pytest.mark.asyncio
async def test_sweep_in_flight_at_teardown_does_not_rearm_pages(sh, clock):
    c, s = sh(soc=30, cmd=48, local=48)
    wv = c._write_verifier
    orig = wv._sweep_surface
    fired = []

    async def _sweep_then_teardown(battery, surface):
        await orig(battery, surface)
        if not fired:
            fired.append(1)
            wv.cancel_all()
    wv._sweep_surface = _sweep_then_teardown
    await wv.reversion_sweep()
    assert wv._episode_pages_torn_down is True
    # A sweep started after the teardown (re-setup) re-arms.
    wv._sweep_surface = orig
    await wv.reversion_sweep()
    assert wv._episode_pages_torn_down is False


@pytest.mark.asyncio
async def test_gate_close_pages_owned_by_their_own_call(sh, clock):
    c, s = sh(soc=30, cmd=48, local=48)
    await strategy_tick(c, s, clock, True)
    wv = c._write_verifier
    e = ep(c)
    e.first_page = "high"
    e.first_page_at = clock.t
    stolen = []
    orig = wv._emit_anomaly

    async def _emit(surface, typ, extra):
        if typ == "write_episode_close":
            stolen.extend(wv.take_episode_pages())   # a concurrent call B
        return await orig(surface, typ, extra)
    wv._emit_anomaly = _emit
    at(c, clock, 300)
    s._last_charge_from_grid_command = True
    await wv.cfg_resend_gate("switch.turn_off", CLOUD_CFG)
    mine = wv.take_episode_pages()
    assert stolen == []
    assert [p["title"] for p in mine] == [RESOLVED]


@pytest.mark.asyncio
async def test_restart_gate_different_value_before_ledger_moves_closes_old(
    sh, clock, monkeypatch,
):
    """The gate opens ON while the ledger still says OFF and no fresh desire
    (the tap stamps after the call): the VALUE being opened decides."""
    c, s = sh(soc=30, cmd=48, local=48, period="peak")
    c2, s2 = await _critical_stuck_on_then_restart(c, s, clock, monkeypatch)
    s2._last_charge_from_grid_command = False
    s2._last_charge_from_grid_desired = None
    wv = c2._write_verifier
    assert await wv.cfg_resend_gate("switch.turn_on", CLOUD_CFG) is False
    queued = wv.take_episode_pages()
    assert [(p["severity"], p["title"]) for p in queued] == [
        ("critical", RESOLVED)]
    assert "no longer needed" in queued[0]["message"]
    assert CFG not in wv._page_memory()


@pytest.mark.asyncio
async def test_gate_supersede_close_owned_by_its_own_call(sh, clock):
    c, s = sh(soc=30, cmd=48, local=48)
    await strategy_tick(c, s, clock, True)
    wv = c._write_verifier
    e = ep(c)
    e.first_page = "high"
    e.first_page_at = clock.t
    stolen = []
    orig = wv._emit_anomaly

    async def _emit(surface, typ, extra):
        if typ == "write_episode_close":
            stolen.extend(wv.take_episode_pages())
        return await orig(surface, typ, extra)
    wv._emit_anomaly = _emit
    at(c, clock, 300)
    # CM path flipped the ledger after our send: the supersede step closes.
    s._last_charge_from_grid_command = False
    s._last_charge_from_grid_command_at = clock.t
    await wv.cfg_resend_gate("switch.turn_on", CLOUD_CFG)
    mine = wv.take_episode_pages()
    assert stolen == []
    assert [p["title"] for p in mine] == [RESOLVED]


def test_cfg_off_stakes_follow_the_tou_rank_not_the_period_name():
    """The CFG-OFF stakes use the shared TOU rank (above the season's bottom
    rate), not period-name literals: a tariff whose 'peak' sits at the bottom
    rate is S3, an 'off_peak' ranked above the bottom is S1. A ctx with no
    ranked flag falls back to the helper's pinned legacy rule."""
    from custom_components.universal_room_automation.domain_coordinators import (
        energy_write_verify as _ewv,
    )
    cfg = _ewv.WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID
    assert _ewv.episode_stakes(cfg, False, {"period": "peak", "above_bottom": False}) == "S3"
    assert _ewv.episode_stakes(cfg, False, {"period": "off_peak", "above_bottom": True}) == "S1"
    assert _ewv.episode_stakes(cfg, False, {"period": "peak"}) == "S1"
    assert _ewv.episode_stakes(cfg, False, {"period": "off_peak"}) == "S3"


def test_episode_ctx_ranks_the_period_through_the_tou_engine(sh, clock):
    """Wire-in: `_episode_ctx` asks the live TOU engine for the season rank,
    so a tariff that puts 'peak' at its bottom rate yields above_bottom False."""
    from types import SimpleNamespace
    c, s = sh(soc=30, cmd=48, local=48)
    tou = SimpleNamespace(
        get_current_period=lambda now: "peak",
        get_season=lambda now: "winter",
        period_rank=lambda season, period: 0,
    )
    battery = SimpleNamespace(_tou=tou)
    ctx = c._write_verifier._episode_ctx(battery, clock.t)
    assert ctx["period"] == "peak" and ctx["above_bottom"] is False
    tou.period_rank = lambda season, period: 2
    ctx = c._write_verifier._episode_ctx(battery, clock.t)
    assert ctx["above_bottom"] is True
