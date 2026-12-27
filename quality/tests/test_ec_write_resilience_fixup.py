"""v5.109.18 fix-up — Enphase write resilience review findings A/B/C/D.

Reviews: docs/reviews/code-review/v5.109.18_ec_write_resilience_{A,B,C,D}.md.
Same harness as test_ec_write_resilience.py (REAL BatteryStrategy `_result`,
REAL `_execute_service_action` gate + tap, REAL WriteVerifier). Every test
injects time through the frozen `clock`; oracles are hardcoded literals.

Each test names the finding it anchors and goes RED when that one site is
neutered (drill table in the README / review fix-up sections).
"""
from __future__ import annotations

import asyncio
import json
import types
from datetime import timedelta
from types import SimpleNamespace

import pytest

from _reserve_governor_harness import _st, _settle, clock  # noqa: F401
from test_ec_write_resilience import (  # noqa: F401 — fixtures
    BACKOFF_EID,
    CFG,
    CLOUD_CFG,
    REACH_EID,
    RES,
    T,
    W,
    _landed_then_cloud_flip,
    _registry,
    anomalies,
    at,
    cfg_calls,
    ep,
    make,
    pages,
    reg,
    refresh,
    send,
    set_cloud_cfg,
    setk,
    sh,
    smp,
    strategy_tick,
    sweep,
)

from custom_components.universal_room_automation.domain_coordinators import (
    energy_write_verify as ewv,
)
from custom_components.universal_room_automation.domain_coordinators.energy import (
    EnergyCoordinator,
)


def _closes(c):
    return anomalies(c, "write_episode_close")


def _cm_off_action(c, s, monkeypatch):
    """Drive the REAL `EnergyCoordinator._evaluate_battery` (the TOU
    transition path) with a strategy decision that turns CFG OFF. Returns
    the CoordinatorActions it built (the manager executes them; never
    `_execute_service_action`)."""
    decision = {
        "actions": [{"service": "switch.turn_off", "target": CLOUD_CFG,
                     "data": {}}],
        "reason": "TOU transition", "soc": 40,
    }
    monkeypatch.setattr(s, "determine_mode", lambda *a, **k: dict(decision))
    c._tou = SimpleNamespace(get_current_period=lambda *a: "mid_peak",
                             get_season=lambda *a: "winter")
    c._is_any_evse_charging = lambda: False
    return c._evaluate_battery()


async def _cm_execute(c, clock, actions):
    """The CoordinatorManager executes the ServiceCallAction directly."""
    for a in actions:
        dom, svc = a.service.split(".", 1)
        await c.hass.services.async_call(dom, svc, dict(a.service_data),
                                         blocking=True)
    set_cloud_cfg(c, clock, "off")


async def _landed_on(c, s, clock):
    await strategy_tick(c, s, clock, True)
    set_cloud_cfg(c, clock, "on")
    at(c, clock, 300)
    c.power = (16.1, 18.5, 0.0)
    await sweep(c, clock)
    assert ep(c).outcome == "landed"


# ===========================================================================
# Decision 1 — B1 / D-HIGH-1 / D-MED-1: CFG supersession on ledger / desire
# ===========================================================================
@pytest.mark.asyncio
async def test_cm_path_off_at_tou_boundary_no_rollback_page(sh, clock, monkeypatch):
    """S2 ON landed via the tick path; at the TOU boundary the manager path
    turns CFG OFF (never through the gate). The next sweeps see the cloud
    off + an idle battery: the ON episode is superseded (URA's own change),
    never rolled_back, and no page goes out."""
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_on(c, s, clock)
    on_id = ep(c).episode_id
    at(c, clock, 900)
    acts = await _cm_off_action(c, s, monkeypatch)
    assert [a.service for a in acts] == ["switch.turn_off"]
    await _cm_execute(c, clock, acts)
    assert s._last_charge_from_grid_command is False   # manager-path stamp
    c.power = (0.1, 2.4, 0.0)
    for t in (1000, 1060, 1120):
        at(c, clock, t)
        await sweep(c, clock)
    closes = _closes(c)
    assert closes[-1]["episode_id"] == on_id
    assert closes[-1]["reason"] == "superseded"
    assert all(x["outcome"] != "rolled_back" for x in closes)
    assert pages(c) == []
    assert ep(c) is None


@pytest.mark.asyncio
async def test_cm_path_off_then_tick_on_sends_immediately(sh, clock, monkeypatch):
    """Manager-path OFF, then (before any sweep) the tick path wants ON
    again: the gate sees the episode's value equal to the new send but the
    CFG ledger says OFF → supersede + open → the ON is SENT now, not treated
    as a backoff re-send."""
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_on(c, s, clock)
    at(c, clock, 900)
    await _cm_execute(c, clock, await _cm_off_action(c, s, monkeypatch))
    at(c, clock, 960)
    await strategy_tick(c, s, clock, True, sweep=False)
    assert cfg_calls(c) == ["turn_on", "turn_off", "turn_on"]
    assert [x["kind"] for x in ep(c).sends] == ["open"]
    assert _closes(c)[-1]["reason"] == "superseded"


@pytest.mark.asyncio
async def test_cm_path_off_evidence_supersedes(sh, clock, monkeypatch):
    """Witness off (cloud fallback): a ROUTED `reverted` after the manager
    turned CFG OFF supersedes the ON episode and opens nothing (the desire
    is still the stale ON) → no rollback page."""
    setk(monkeypatch, "DEFAULT_CFG_OUTCOME_CHARGE_W", 0)
    c, s = sh(soc=30, cmd=48, local=48)
    await strategy_tick(c, s, clock, True, sweep=False)
    set_cloud_cfg(c, clock, "on")
    at(c, clock, 600)
    await _cm_execute(c, clock, await _cm_off_action(c, s, monkeypatch))
    await c._write_verifier._maybe_fire_nm(CFG, "t", "m", alert_type="reverted")
    await _settle()
    assert pages(c) == []
    assert _closes(c)[-1]["reason"] == "superseded"
    assert ep(c) is None


@pytest.mark.asyncio
async def test_desire_off_without_send_supersedes(sh, clock):
    """D-MED-1: ON sent, the cloud dropped it (switch stays OFF); at +600 the
    strategy no longer wants ON (from +300). The switch reads OFF so no `turn_off` is
    emitted; the ON episode is still superseded quietly → no never_landed
    HIGH page."""
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (0.1, 2.4, 0.0)
    await strategy_tick(c, s, clock, True)
    assert cfg_calls(c) == ["turn_on"]
    for t in range(300, 2401, 300):
        at(c, clock, t)
        await strategy_tick(c, s, clock, False)
    assert cfg_calls(c) == ["turn_on"]
    assert pages(c) == []
    assert _closes(c)[-1]["reason"] == "superseded"


# ===========================================================================
# Decision 2 — A-HIGH-1: reserve nudge is the same desire
# ===========================================================================
@pytest.mark.asyncio
async def test_reserve_nudge_alternation_one_episode_one_critical(sh, clock):
    """Inclement floor 50, the reserve write is stuck (witness 20). The
    ladder alternates the dispatched value 50 / 51 (same-value nudge): one
    episode, exactly one CRITICAL, never a 'URA changed the command' close."""
    c, s = sh(soc=30, cmd=50, local=20)
    s._last_inclement_decision = SimpleNamespace(
        preonset_floor=50, hold_depth="allow_discharge", reserve_floor=10)
    wv = c._write_verifier
    # Round 2 D2-LOW-1: the 50/51 alternation is the nudge URA applied.
    s._reserve_last_nudge_pair = (50, 51)
    for i, val in enumerate([50, 51, 50, 51, 50, 51]):
        at(c, clock, i * 300)
        s._last_reserve_level = val
        refresh(c, clock)
        await wv._maybe_fire_nm(RES, "t", "m", alert_type="persistent_mismatch")
        await sweep(c, clock)
    assert [(p["severity"], p["title"]) for p in pages(c)] == [
        ("critical", "Battery reserve not applied")]
    assert len(anomalies(c, "write_episode_open")) == 1
    assert [x for x in _closes(c) if x["reason"] == "superseded"] == []


@pytest.mark.asyncio
async def test_reserve_episode_opened_at_nudge_is_s1(sh, clock):
    """The episode opens while the ledger holds the NUDGED value 51 for
    floor 50: stakes still S1 (CRITICAL)."""
    c, s = sh(soc=30, cmd=51, local=20)
    s._last_inclement_decision = SimpleNamespace(
        preonset_floor=50, hold_depth="allow_discharge", reserve_floor=10)
    await c._write_verifier._maybe_fire_nm(
        RES, "t", "m", alert_type="persistent_mismatch")
    assert ep(c, RES).stakes == "S1"
    assert [p["severity"] for p in pages(c)] == ["critical"]


def test_episode_stakes_nudge_floor_literals():
    ctx = {"local_reserve": 49, "protected_floors": (50,)}
    assert ewv.episode_stakes(RES, 51, ctx) == "S1"
    assert ewv.episode_stakes(RES, 50, ctx) == "S1"
    # witness at the floor (50) with the nudged command 51: not below it
    assert ewv.episode_stakes(RES, 51, {"local_reserve": 50,
                                        "protected_floors": (50,)}) != "S1"
    assert ewv.episode_stakes(RES, 52, ctx) != "S1"


@pytest.mark.asyncio
async def test_reserve_real_desire_move_still_supersedes(sh, clock):
    """A real move (48 → 60) still supersedes (WV130)."""
    c, s = sh(soc=30, cmd=48, local=30)
    wv = c._write_verifier
    await wv._maybe_fire_nm(RES, "t", "m", alert_type="persistent_mismatch")
    assert ep(c, RES).value == 48
    s._last_reserve_level = 60
    await sweep(c, clock)
    assert _closes(c)[-1]["reason"] == "superseded"


@pytest.mark.asyncio
async def test_reserve_real_desire_move_supersedes_on_evidence(sh, clock):
    """WV134: the evidence path supersedes on a real move too."""
    c, s = sh(soc=30, cmd=48, local=30)
    wv = c._write_verifier
    await wv._maybe_fire_nm(RES, "t", "m", alert_type="persistent_mismatch")
    s._last_reserve_level = 60
    await wv._maybe_fire_nm(RES, "t", "m", alert_type="persistent_mismatch")
    assert _closes(c)[-1]["reason"] == "superseded"
    assert ep(c, RES).value == 60


@pytest.mark.asyncio
async def test_cfg_headroom_nudged_command_not_pending(sh, clock):
    """`_cfg_headroom_state`: local 50 vs commanded 51 (nudge) is NOT a
    pending reserve; 50 vs 53 is."""
    c, s = sh(soc=30, cmd=51, local=50)
    assert c._write_verifier._cfg_headroom_state(s) is None
    s._last_reserve_level = 53
    assert c._write_verifier._cfg_headroom_state(s) == "abstain_reserve_pending"


@pytest.mark.asyncio
async def test_cfg_headroom_pending_ladder_and_local_preferred(sh, clock, monkeypatch):
    """WV60: the pending ladder → abstain_reserve_pending. WV64: R is the
    local witness when fresh (local 41, cmd 40 nudge, SOC 38.5: 2.5 >= 2 →
    no abstain; commanded would give 1.5 → abstain)."""
    c, s = sh(soc=38.5, cmd=40, local=41)
    wv = c._write_verifier
    assert wv._cfg_headroom_state(s) is None
    monkeypatch.setattr(wv, "is_pending_episode_active", lambda surface: True)
    assert wv._cfg_headroom_state(s) == "abstain_reserve_pending"


# ===========================================================================
# Decision 3 — B2 / D-LOW-1: the page goes out AFTER the write
# ===========================================================================
@pytest.mark.asyncio
async def test_supersede_page_sent_after_the_write(sh, clock):
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (0.1, 2.4, 0.0)
    await send(c, clock, True)
    for t in range(300, 1801, 300):
        at(c, clock, t)
        await sweep(c, clock)
    assert [p["severity"] for p in pages(c)] == ["high"]
    order = []
    orig_svc = c.hass.services.async_call

    async def _svc(domain, svc, data, blocking=False, **kw):
        order.append(("write", svc))
        await orig_svc(domain, svc, data, blocking=blocking)
    c.hass.services = SimpleNamespace(async_call=_svc)
    orig_nm = c._send_nm_alert

    async def _nm(**kw):
        order.append(("page", kw["title"]))
        await orig_nm(**kw)
    c._send_nm_alert = _nm
    at(c, clock, 1900)
    await send(c, clock, False)
    assert order == [("write", "turn_off"),
                     ("page", "Charge from grid write resolved")]


@pytest.mark.asyncio
async def test_slow_nm_never_delays_value_change(sh, clock):
    """A Notification Manager that never answers cannot hold the write: the
    OFF is dispatched and `_execute_service_action` returns; the pending
    page task is tracked and cancelled by `cancel_all`."""
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (0.1, 2.4, 0.0)
    await send(c, clock, True)
    for t in range(300, 1801, 300):
        at(c, clock, t)
        await sweep(c, clock)
    hang = asyncio.Event()

    async def _nm(**kw):
        await hang.wait()
    c._send_nm_alert = _nm
    at(c, clock, 1900)
    act = {"service": "switch.turn_off", "target": CLOUD_CFG, "data": {}}
    r = await asyncio.wait_for(c._execute_service_action(dict(act)), 1.0)
    assert r is not None and r.ok
    assert cfg_calls(c)[-1] == "turn_off"
    tasks = c._write_verifier._episode_page_tasks
    assert len(tasks) == 1
    c._write_verifier.cancel_all()
    await _settle()
    assert all(t.cancelled() for t in tasks) or tasks == set()


# ===========================================================================
# Decision 4 — B3: the first real send of a zero-send episode goes out
# ===========================================================================
@pytest.mark.asyncio
async def test_evidence_opened_episode_first_send_not_suppressed(sh, clock):
    c, s = sh(soc=30, cmd=48, local=48)
    s._last_charge_from_grid_command = True
    await c._write_verifier._maybe_fire_nm(CFG, "t", "m", alert_type="mismatch")
    assert ep(c) is not None and ep(c).sends == []
    at(c, clock, 60)
    await send(c, clock, True)
    assert cfg_calls(c) == ["turn_on"]
    assert ep(c).sends[0]["kind"] == "open"
    assert ep(c).slot_anchor == c.t0 + timedelta(seconds=60)


# ===========================================================================
# Decision 5 — B4: a page sent before a restart still gets its close
# ===========================================================================
@pytest.mark.asyncio
async def test_restart_keeps_close_notice(sh, clock, monkeypatch):
    c, s = sh(soc=30, cmd=48, local=48, period="peak")
    c.power = (16.0, 18.4, 0.0)
    set_cloud_cfg(c, clock, "on")
    for t in range(0, 2101, 300):
        at(c, clock, t)
        await strategy_tick(c, s, clock, False)
        set_cloud_cfg(c, clock, "on", at=clock.t + timedelta(seconds=2))
    assert [p["severity"] for p in pages(c)] == ["critical"]
    payload = json.loads(json.dumps(c._write_verifier.dump_records_for_persist()))
    assert payload["_episode_pages"][CFG]["first_page"] == "critical"
    # --- restart: a fresh coordinator + verifier, KV restored ----------
    at(c, clock, 2400)
    c2, s2 = make(clock, monkeypatch, soc=30, cmd=48, local=48, period="peak")
    c2._write_verifier.restore_records_from_persist(payload)
    c2.power = (0.1, 2.4, 0.0)
    set_cloud_cfg(c2, clock, "on")
    await strategy_tick(c2, s2, clock, False)       # first post-boot send
    set_cloud_cfg(c2, clock, "off")
    for t in (300, 600):
        clock.t = clock.t + timedelta(seconds=300)
        await sweep(c2, clock)
    ps = pages(c2)
    assert [(p["severity"], p.get("quiet", False), p["title"]) for p in ps] == [
        ("critical", True, "Charge from grid write resolved")]


@pytest.mark.asyncio
async def test_persist_payload_unchanged_when_nothing_paged(sh, clock):
    c, s = sh()
    assert "_episode_pages" not in c._write_verifier.dump_records_for_persist()


# ===========================================================================
# Decision 6 / 11 — page memory (expiry reopen, reserve revert cycle)
# ===========================================================================
@pytest.mark.asyncio
async def test_expiry_reopen_same_value_inherits_page(sh, clock):
    """S2 ON never lands for > 6 h: one HIGH, one plain expiry close; the
    reopened episode for the same value sends no new first page, and when
    it finally lands the operator gets the 'resolved' close."""
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (0.1, 2.4, 0.0)
    set_cloud_cfg(c, clock, "off")
    for t in range(0, 21600 + 3601, 300):
        at(c, clock, t)
        await strategy_tick(c, s, clock, True)
    ps = pages(c)
    assert [p["title"] for p in ps] == [
        "Charge from grid not applied", "Charge from grid still not applied"]
    c.power = (16.1, 18.5, 0.0)
    for t in (25500, 25800):
        at(c, clock, t)
        await strategy_tick(c, s, clock, True)
    assert [p["title"] for p in pages(c)][2:] == ["Charge from grid write resolved"]


@pytest.mark.asyncio
async def test_page_memory_inherit_gap_literal(sh, clock):
    """Round 2 D2-HIGH-1 / D2-MED-1: an UNRESOLVED (expired) paged episode's
    state is inherited by a same-value episode opened 1799 s after it
    closed; at 1801 s the new episode pages fresh."""
    for gap, inherits in ((1799, True), (1801, False)):
        c, s = sh(soc=30, cmd=48, local=48)
        c.power = (0.1, 2.4, 0.0)
        await send(c, clock, True)
        for t in range(300, 1801, 300):
            at(c, clock, t)
            await sweep(c, clock)
        assert [p["severity"] for p in pages(c)] == ["high"]
        wv = c._write_verifier
        at(c, clock, 20000)
        await wv._close_episode(ep(c), "expired", clock.t)
        at(c, clock, 20000 + gap)
        new = await wv._open_episode(CFG, True, clock.t, s)
        assert (new.first_page == "high") is inherits, gap


@pytest.mark.asyncio
async def test_reserve_revert_after_resolved_pages_again(sh, clock):
    """Round 2 D2-HIGH-1 (review repro): floor 60, witness 20 (S1). Each
    revert that follows a RESOLVED landing is a new episode: it pages its
    own CRITICAL first page and its own resolved close (3 cycles → 3 + 3)."""
    c, s = sh(soc=30, cmd=60, local=20)
    s._last_inclement_decision = SimpleNamespace(
        preonset_floor=60, hold_depth="allow_discharge", reserve_floor=10)
    wv = c._write_verifier
    for cyc in range(3):
        at(c, clock, cyc * 28800)
        c.local = 20
        refresh(c, clock)
        await wv._maybe_fire_nm(RES, "t", "m", alert_type="reverted")
        c.local = 60
        refresh(c, clock)
        await wv._episode_cloud_confirms(RES)
    crit = [p for p in pages(c) if p["severity"] == "critical"
            and not p.get("quiet")]
    assert len(crit) == 3
    assert len([p for p in pages(c) if p.get("quiet")]) == 3


# ===========================================================================
# Decision 7 — B6: kill = old attribute set
# ===========================================================================
@pytest.mark.asyncio
async def test_kill_status_attrs_have_no_episode_keys(sh, clock, monkeypatch):
    from _ec_write_episode_legacy import pin_legacy_write_paging
    pin_legacy_write_paging(monkeypatch)
    c, s = sh()
    a = c._write_verifier.get_status_attrs()
    assert not {"cfg_outcome", "cfg_outcome_at", "write_episode"} & set(a)


# ===========================================================================
# Decision 8 — A-MED-1: never_landed from the rollback instant
# ===========================================================================
@pytest.mark.asyncio
async def test_never_landed_from_rollback_instant(sh, clock):
    """After a rollback at +1080 s the re-send does not land; never_landed
    is judged 1800 s after the ROLLBACK (pending at +2700, decided by +2880),
    not from the episode open."""
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_then_cloud_flip(c, s, clock)
    c.power = (0.1, 2.4, 0.0)
    for t in (1020, 1080):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "rolled_back"
    for t in range(1140, 2701, 60):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "rolled_back"
    at(c, clock, 2900)
    await sweep(c, clock)
    assert ep(c).outcome == "never_landed"


def test_never_landed_anchor_pure_literals():
    """Pure: send at +900 (latest re-send), unlanded since 0: at 1799 s
    pending, at 1800 s never_landed (OFF leg, window 240 from the send)."""
    s_ = [smp(t, 16.0, 18.4, 0.0) for t in range(60, 1800, 120)]
    o = ewv.classify_cfg_outcome
    kw = dict(cloud_on=None, cloud_changed_at=None, headroom=None, **W,
              unlanded_since=T)
    assert o(False, T + timedelta(seconds=900), s_,
             T + timedelta(seconds=1799), **kw) == "pending"
    assert o(False, T + timedelta(seconds=900), s_,
             T + timedelta(seconds=1800), **kw) == "never_landed"


# ===========================================================================
# Decision 10 — D-MED-2: no witness verdict = pending; cloud-only caps at HIGH
# ===========================================================================
@pytest.mark.asyncio
async def test_zero_sample_reverted_is_pending(sh, clock):
    """Repro B: a ROUTED `reverted` opens an episode with zero samples →
    pending, no page (was: rolled_back page on the first sweep)."""
    c, s = sh(soc=30, cmd=48, local=48)
    s._last_charge_from_grid_command = True
    await c._write_verifier._maybe_fire_nm(CFG, "t", "m", alert_type="reverted")
    assert ep(c).outcome == "pending"
    assert pages(c) == []


@pytest.mark.asyncio
async def test_cloud_only_fallback_never_critical(sh, clock):
    """Envoy dropped (no witness verdict) for the whole window, S1 (inclement
    pre-onset floor): the cloud's persistent_mismatch pages HIGH, labelled
    'not confirmed at the battery', never CRITICAL."""
    c, s = sh(soc=30, cmd=48, local=48)
    s._last_inclement_decision = SimpleNamespace(
        preonset_floor=60, hold_depth="allow_discharge", reserve_floor=10)
    c.power = (None, None, None)
    await send(c, clock, True)
    for t in range(300, 1801, 300):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).stakes == "S1"
    assert ep(c).physics_outcome == "undecided_no_power"
    assert pages(c) == []
    await c._write_verifier._maybe_fire_nm(
        CFG, "t", "m", alert_type="persistent_mismatch")
    ps = pages(c)
    assert [p["severity"] for p in ps] == ["high"]
    assert "(not confirmed at the battery)" in ps[0]["message"]


# ===========================================================================
# Decision 12 — D-MED-4: second rollback after a resolved close pages again
# ===========================================================================
@pytest.mark.asyncio
async def test_second_rollback_after_resolved_pages_and_expiry_close(sh, clock):
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_then_cloud_flip(c, s, clock)
    c.power = (0.1, 2.4, 0.0)
    for t in (1020, 1080):
        at(c, clock, t)
        await sweep(c, clock)
    at(c, clock, 1081)
    await strategy_tick(c, s, clock, True, sweep=False)   # rollback re-send
    set_cloud_cfg(c, clock, "on")
    c.power = (16.1, 18.5, 0.0)
    at(c, clock, 1200)
    await sweep(c, clock)
    assert [p["title"] for p in pages(c)] == [
        "Charge from grid rolled back", "Charge from grid write resolved"]
    set_cloud_cfg(c, clock, "off", at=c.t0 + timedelta(seconds=1300))
    c.power = (0.1, 2.4, 0.0)
    for t in (1400, 1460):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "rolled_back"
    assert [p["title"] for p in pages(c)][2:] == ["Charge from grid rolled back"]
    for t in range(1800, 21601, 1800):
        at(c, clock, t)
        await sweep(c, clock)
    assert [p["title"] for p in pages(c)][3:] == [
        "Charge from grid still not applied"]


# ===========================================================================
# Decision 13 — LOWs
# ===========================================================================
def test_resend_offsets_clamped_literals():
    f = ewv.resend_slot_offset_s
    assert f(3, 300, 0, 3600) == 900          # factor 0 → 1 (fixed step)
    assert f(3, 300, 0.5, 3600) == 900        # factor < 1 → 1
    assert f(2, 300, 2, 0) == 600             # cap <= 0 → base
    assert f(3, 600, 2, 300) == 900           # BASE > CAP: every cap


@pytest.mark.asyncio
async def test_kill_sends_every_tick_even_under_cloud_hold(sh, clock, monkeypatch):
    """WV7 as a named assertion: BASE = 0 is today's every-tick re-send,
    recorded as `kill`, and the cloud-state hold is NOT consulted."""
    setk(monkeypatch, "DEFAULT_CFG_RESEND_BASE_S", 0)
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    _st(c.hass, REACH_EID, "off", lu=clock.t)
    for t in (60, 120):
        at(c, clock, t)
        await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 3
    assert [x["kind"] for x in ep(c).sends] == ["open", "kill", "kill"]


@pytest.mark.asyncio
async def test_slot_loop_bounded(sh, clock, monkeypatch):
    """The overdue-slot collapse loop stops at CFG_RESEND_SLOT_LOOP_MAX."""
    setk(monkeypatch, "CFG_RESEND_SLOT_LOOP_MAX", 2)
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    at(c, clock, 20000)
    await strategy_tick(c, s, clock, False)
    assert ep(c).slot_k == 4


@pytest.mark.asyncio
async def test_overdue_slots_collapse_to_one_send(sh, clock):
    """WV19: a tick at +40 min sends once and skips the overdue slots
    (+5/+15/+35): the next tick at +45 min is suppressed (slot 4 = +75)."""
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    at(c, clock, 2400)
    await strategy_tick(c, s, clock, False)
    at(c, clock, 2700)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 2
    assert ep(c).slot_k == 4


def test_rollback_pair_must_be_within_confirm():
    """A-LOW-2: two opposite samples after 600 s of the flip are not a
    rollback; within 600 s they are (literal 600)."""
    flip = T
    late = [smp(700, 0.1, 2.4, 0.0), smp(760, 0.1, 2.4, 0.0)]
    early = [smp(500, 0.1, 2.4, 0.0), smp(600, 0.1, 2.4, 0.0)]
    r = ewv.classify_cfg_rollback
    assert r(True, flip, late, charge_w=3000, off_w=1000, confirm_s=600) is None
    assert r(True, flip, early, charge_w=3000, off_w=1000,
             confirm_s=600) == "rolled_back"


def test_rollback_needs_two_consecutive_opposite():
    """WV94: a single noisy opposite sample between charging samples is not
    a rollback."""
    samples = [smp(60, 16.1, 18.5, 0.0), smp(120, 0.1, 2.4, 0.0),
               smp(180, 16.1, 18.5, 0.0), smp(240, 0.1, 2.4, 0.0),
               smp(300, 16.1, 18.5, 0.0)]
    assert ewv.classify_cfg_rollback(
        True, T, samples, charge_w=3000, off_w=1000, confirm_s=600) is None


def test_rollback_ignores_samples_before_flip():
    """WV96: opposite samples BEFORE the flip do not count."""
    samples = [smp(-120, 0.1, 2.4, 0.0), smp(-60, 0.1, 2.4, 0.0),
               smp(60, 16.1, 18.5, 0.0)]
    assert ewv.classify_cfg_rollback(
        True, T, samples, charge_w=3000, off_w=1000, confirm_s=600) is None


def test_outcome_cloud_change_before_send_not_rollback():
    """WV93: a cloud switch that changed before the send is never a flip."""
    s_ = [smp(60, 16.1, 18.5, 0.0), smp(120, 0.1, 2.4, 0.0),
          smp(180, 0.1, 2.4, 0.0)]
    o = ewv.classify_cfg_outcome(
        True, T, s_, T + timedelta(seconds=200), cloud_on=False,
        cloud_changed_at=T - timedelta(seconds=10), headroom=None, **W)
    assert o == "landed"
    o2 = ewv.classify_cfg_outcome(
        True, T, s_, T + timedelta(seconds=200), cloud_on=False,
        cloud_changed_at=T + timedelta(seconds=90), headroom=None, **W)
    assert o2 == "rolled_back"


def test_off_leg_window_is_240():
    """WV90: OFF uses the 240 s window: an opposite sample at +300 then a
    pass → landed_late; the same on the ON leg (480 s) → landed."""
    s_off = [smp(300, 16.0, 18.4, 0.0), smp(400, 0.1, 2.4, 0.0)]
    assert ewv.classify_cfg_outcome(
        False, T, s_off, T + timedelta(seconds=500), cloud_on=None,
        cloud_changed_at=None, headroom=None, **W) == "landed_late"
    s_on = [smp(300, 0.1, 2.4, 0.0), smp(400, 16.0, 18.4, 0.0)]
    assert ewv.classify_cfg_outcome(
        True, T, s_on, T + timedelta(seconds=500), cloud_on=None,
        cloud_changed_at=None, headroom=None, **W) == "landed"


def test_in_window_filter_ignores_samples_after_late():
    """WV89: a missing sample after the 1800 s window does not block
    never_landed."""
    s_ = [smp(t, 0.1, 2.4, 0.0) for t in range(60, 1800, 120)]
    s_.append(smp(1900, None, None, None))
    assert ewv.classify_cfg_outcome(
        True, T, s_, T + timedelta(seconds=1950), cloud_on=None,
        cloud_changed_at=None, headroom=None, **W) == "never_landed"


@pytest.mark.asyncio
async def test_cloud_hold_fails_open_when_cfg_not_enphase_ev(sh, clock, reg):
    """A-LOW-3: the CFG write entity is not an enphase_ev entity → the
    cloud-state hold never applies (an enphase_ev 'unreachable' elsewhere
    is ignored)."""
    r = _registry()
    r.entities[CLOUD_CFG].platform = "other_integration"
    reg["r"] = r
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    _st(c.hass, REACH_EID, "off", lu=clock.t)
    at(c, clock, 300)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 2


@pytest.mark.asyncio
async def test_cloud_hold_ambiguous_key_fails_open(sh, clock, reg):
    """Two cloud_reachable entities in the CFG entity's own entry: the key
    is ambiguous → no hold from it."""
    reg["r"].add("binary_sensor.second_reach", "enphase_ev", "u9",
                 translation_key="cloud_reachable", config_entry_id="ce1")
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    _st(c.hass, REACH_EID, "off", lu=clock.t)
    at(c, clock, 300)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 2


# ===========================================================================
# Decision 14 — Review C untested sites
# ===========================================================================
class _NM:
    def __init__(self):
        self.calls = []

    async def async_notify(self, **kw):
        self.calls.append(kw)
        return True


@pytest.mark.asyncio
@pytest.mark.parametrize("kw,expect", [
    ({}, {}),
    ({"quiet": True}, {"quiet": True}),
    ({"summary_only": True}, {"summary_only": True}),
    ({"quiet": True, "summary_only": True},
     {"quiet": True, "summary_only": True}),
])
async def test_send_nm_alert_passes_quiet_and_summary_only(sh, clock, kw, expect):
    """EN8/EN9/EN10: the REAL `_send_nm_alert` forwards quiet / summary_only
    to `nm.async_notify` (and adds neither when False)."""
    c, s = sh()
    nm = _NM()
    c.hass.data["universal_room_automation"]["notification_manager"] = nm
    await EnergyCoordinator._send_nm_alert(
        c, title="t", message="m", severity="high", hazard_type="h",
        location="battery", **kw)
    got = {k: nm.calls[0][k] for k in ("quiet", "summary_only")
           if k in nm.calls[0]}
    assert got == expect


@pytest.mark.asyncio
async def test_episode_pages_reach_nm_with_flags(sh, clock):
    """End to end through the REAL `_send_nm_alert`: the close notice
    reaches NM quiet, the landed-late line reaches NM summary_only."""
    c, s = sh(soc=30, cmd=48, local=48)
    nm = _NM()
    c.hass.data["universal_room_automation"]["notification_manager"] = nm
    c._send_nm_alert = types.MethodType(EnergyCoordinator._send_nm_alert, c)
    await send(c, clock, True)
    c.power = (0.1, 2.4, 0.0)
    for t in (300, 600):
        at(c, clock, t)
        await sweep(c, clock)
    c.power = (16.1, 18.5, 0.0)
    at(c, clock, 900)
    await sweep(c, clock)
    assert [(x["title"], x.get("summary_only")) for x in nm.calls] == [
        ("Charge from grid applied late", True)]
    c2, s2 = sh(soc=30, cmd=48, local=48)
    nm2 = _NM()
    c2.hass.data["universal_room_automation"]["notification_manager"] = nm2
    c2._send_nm_alert = types.MethodType(EnergyCoordinator._send_nm_alert, c2)
    c2.power = (0.1, 2.4, 0.0)
    await send(c2, clock, True)
    for t in range(300, 1801, 300):
        clock.t = c2.t0 + timedelta(seconds=t)
        await sweep(c2, clock)
    clock.t = c2.t0 + timedelta(seconds=1900)
    await send(c2, clock, False)
    assert [(x["title"], x.get("quiet")) for x in nm2.calls] == [
        ("Charge from grid not applied", None),
        ("Charge from grid write resolved", True)]


@pytest.mark.asyncio
async def test_stakes_double_rise_bypasses_once(sh, clock):
    """WV15/WV17: ON at S3 → S2 (reserve raised) → S1 (inclement floor):
    exactly one stakes bypass send."""
    c, s = sh(soc=40, cmd=45, local=45)
    c.power = (None, None, None)
    await strategy_tick(c, s, clock, True)
    s._last_reserve_level = 60
    at(c, clock, 60)
    await strategy_tick(c, s, clock, True)
    s._last_inclement_decision = SimpleNamespace(
        preonset_floor=60, hold_depth="allow_discharge", reserve_floor=10)
    at(c, clock, 120)
    await strategy_tick(c, s, clock, True)
    assert [x["kind"] for x in ep(c).sends] == ["open", "stakes_bypass"]


@pytest.mark.asyncio
@pytest.mark.parametrize("surface", [RES, CFG])
@pytest.mark.parametrize("alert_type", [   # plan §D2 table, literal (never
    "cloud_write_leg_unavailable", "self_heal_starvation", "mismatch",  # the
    "reverted", "persistent_mismatch", "dispatch_failed",  # module's own set)
    "reserve_enforced_divergence", "pending_write_stuck",
    "pending_write_stuck_final", "pending_write_standdown",
])
async def test_every_routed_type_never_pages_directly(sh, clock, surface, alert_type):
    """WV30/WV31: each ROUTED alert type on the reserve and CFG surfaces
    sends NO direct (daily-latch) page."""
    c, s = sh(soc=30, cmd=48, local=30)
    s._last_charge_from_grid_command = True
    await c._write_verifier._maybe_fire_nm(surface, "t", "m",
                                           alert_type=alert_type)
    assert [p for p in c.nm if p.get("hazard_type") == "envoy_write_verification"] == []


@pytest.mark.asyncio
async def test_reserve_standdown_alone_is_never_landed(sh, clock):
    """WV124: `pending_write_standdown` alone maps to never_landed (page)."""
    c, s = sh(soc=30, cmd=48, local=30)
    await c._write_verifier._maybe_fire_nm(
        RES, "t", "m", alert_type="pending_write_standdown")
    assert ep(c, RES).outcome == "never_landed"
    assert [p["title"] for p in pages(c)] == ["Battery reserve not applied"]


@pytest.mark.asyncio
async def test_slot_reset_only_on_first_landing(sh, clock):
    """WV126: cloud_disagrees → landed does not restart the schedule."""
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_on(c, s, clock)
    e = ep(c)
    e.outcome = "cloud_disagrees"
    e.slot_anchor = c.t0
    e.slot_k = 3
    e.physics_outcome = "landed"
    await c._write_verifier._episode_evaluate(e, s, clock.t)
    assert (e.slot_k, e.slot_anchor) == (3, c.t0)


@pytest.mark.asyncio
async def test_fallback_landed_not_decisive(sh, clock, monkeypatch):
    """WV127: a cloud-fallback verdict never stamps the trip-wire's
    'decisive' time."""
    setk(monkeypatch, "DEFAULT_CFG_OUTCOME_CHARGE_W", 0)
    c, s = sh(soc=30, cmd=48, local=48)
    await send(c, clock, True)
    await c._write_verifier._episode_cloud_confirms(CFG)
    assert ep(c).outcome == "landed" and ep(c).fallback is True
    assert getattr(c._write_verifier, "_cfg_decisive_at", None) is None


@pytest.mark.asyncio
async def test_gate_exception_fails_open(sh, clock, monkeypatch):
    """EN5: a gate that raises never blocks the write."""
    c, s = sh()

    async def _boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(c._write_verifier, "cfg_resend_gate", _boom)
    act = {"service": "switch.turn_off", "target": CLOUD_CFG, "data": {}}
    for t in (0, 10):
        at(c, clock, t)
        r = await c._execute_service_action(dict(act))
        assert r is not None and r.ok
    assert cfg_calls(c) == ["turn_off", "turn_off"]


@pytest.mark.asyncio
async def test_non_on_off_service_not_gated(sh, clock):
    """WV1: a CFG service other than turn_on / turn_off is never gated."""
    c, s = sh()
    act = {"service": "switch.toggle", "target": CLOUD_CFG, "data": {}}
    for t in (0, 10):
        at(c, clock, t)
        assert (await c._execute_service_action(dict(act))) is not None
    assert c._write_verifier._write_episodes == {}


@pytest.mark.asyncio
async def test_attribution_same_value_cloud_change_not_flip(sh, clock):
    """WV104: a cloud change after the landing that reads the COMMANDED
    value is not a flip."""
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_on(c, s, clock)
    set_cloud_cfg(c, clock, "on", at=c.t0 + timedelta(seconds=600))
    c.power = (0.1, 2.4, 0.0)
    for t in (700, 760, 820):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "landed"
    assert ep(c).cloud_flip_at is None


@pytest.mark.asyncio
async def test_cloud_disagrees_logged_once(sh, clock):
    """WV106/WV113: a resolved flip (cloud_disagrees) is not re-armed by
    the same cloud change; one anomaly row."""
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_then_cloud_flip(c, s, clock)
    for t in range(900, 3001, 300):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "cloud_disagrees"
    assert ep(c).cloud_flip_at is None
    assert len(anomalies(c, "cfg_cloud_disagrees")) == 1


# ---- config extremes -------------------------------------------------------
@pytest.mark.asyncio
async def test_witness_silent_nights_zero_is_off(sh, clock, monkeypatch):
    setk(monkeypatch, "DEFAULT_CFG_WITNESS_SILENT_NIGHTS", 0)
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (None, None, None)
    for day in range(4):
        at(c, clock, day * 86400)
        set_cloud_cfg(c, clock, "off")
        await strategy_tick(c, s, clock, True)
        at(c, clock, day * 86400 + 600)
        set_cloud_cfg(c, clock, "on")
        await strategy_tick(c, s, clock, False)
    assert anomalies(c, "cfg_outcome_witness_silent") == []


def test_inverted_thresholds_literals():
    """OFF_LANDED_W (5000) > CHARGE_W (3000): a sample is grid when
    G_lo >= 3000, else not_grid when G_hi < 5000 — never both, never a
    crash."""
    v = ewv.classify_cfg_sample
    assert v(4000, 4000, 0, 3000, 5000) == "grid"
    assert v(2000, 2000, 0, 3000, 5000) == "not_grid"
    assert v(6000, 6000, 4000, 3000, 5000) == "undecided"


@pytest.mark.asyncio
async def test_base_above_cap_schedule(sh, clock, monkeypatch):
    """RESEND_BASE_S (600) > RESEND_CAP_S (300): every slot is the cap:
    sends at +0, +5, +10 min."""
    setk(monkeypatch, "DEFAULT_CFG_RESEND_BASE_S", 600)
    setk(monkeypatch, "DEFAULT_CFG_RESEND_CAP_S", 300)
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    for t in (0, 300, 600):
        at(c, clock, t)
        await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 3


@pytest.mark.asyncio
async def test_charge_w_zero_takes_no_samples(sh, clock, monkeypatch):
    """WV100: CHARGE_W <= 0 disables the physics witness entirely."""
    setk(monkeypatch, "DEFAULT_CFG_OUTCOME_CHARGE_W", 0)
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (16.1, 18.5, 0.0)
    await send(c, clock, True)
    for t in (300, 600):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).samples == []
    assert ep(c).physics_outcome is None


@pytest.mark.asyncio
async def test_stale_desire_does_not_supersede(sh, clock):
    """The desire conjunct counts only while its stamp is fresh (<= 600 s,
    the existing `_desire_stamp_fresh`): a blind-hold tick that never reached
    `_result` leaves a stale desire, which must not close the episode."""
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (0.1, 2.4, 0.0)
    await strategy_tick(c, s, clock, True)
    s._last_charge_from_grid_desired = False      # stamped at t0, now stale
    at(c, clock, 601)
    await sweep(c, clock)
    assert ep(c) is not None and ep(c).value is True
    assert _closes(c) == []


@pytest.mark.asyncio
async def test_page_memory_gap_runs_from_close_not_first_page(sh, clock):
    """Round 2: the inherit gap runs from the remembered episode's CLOSE
    (+20000 s), not its first page (+1800 s): a reopen at close + 1700 s
    (= page + 19900 s) still inherits."""
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (0.1, 2.4, 0.0)
    await send(c, clock, True)
    for t in range(300, 1801, 300):
        at(c, clock, t)
        await sweep(c, clock)
    wv = c._write_verifier
    at(c, clock, 20000)
    await wv._close_episode(ep(c), "expired", clock.t)
    at(c, clock, 21700)
    new = await wv._open_episode(CFG, True, clock.t, s)
    assert new.first_page == "high"


@pytest.mark.asyncio
async def test_cloud_disagrees_logged_once_across_two_flips(sh, clock):
    """WV113: a second, distinct cloud flip in the same episode that the
    battery again ignores adds no second `cfg_cloud_disagrees` row."""
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_then_cloud_flip(c, s, clock)
    for t in (900, 1100, 1300):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "cloud_disagrees"
    set_cloud_cfg(c, clock, "on", at=c.t0 + timedelta(seconds=1400))
    at(c, clock, 1450)
    await sweep(c, clock)
    set_cloud_cfg(c, clock, "off", at=c.t0 + timedelta(seconds=1500))
    for t in (1800, 2100, 2400):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "cloud_disagrees"
    assert ep(c).flip_resolved == c.t0 + timedelta(seconds=1500)
    assert len(anomalies(c, "cfg_cloud_disagrees")) == 1
