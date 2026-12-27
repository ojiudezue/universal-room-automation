"""v5.109.18 fix-up ROUND 2 — re-review B / D findings.

Reviews: docs/reviews/code-review/v5.109.18_ec_write_resilience_fixup_{B,D}.md.
Same harness as test_ec_write_resilience.py (REAL BatteryStrategy `_result`,
REAL `_execute_service_action` gate + tap, REAL WriteVerifier, frozen clock).
Oracles are hardcoded literals. Each test names the site it anchors.
"""
from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from _reserve_governor_harness import _settle, clock  # noqa: F401
from test_ec_write_resilience import (  # noqa: F401 — fixtures
    CFG,
    CLOUD_CFG,
    RES,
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
    strategy_tick,
    sweep,
)


def _closes(c):
    return anomalies(c, "write_episode_close")


async def _critical_stuck_on_then_restart(c, s, clock, monkeypatch):
    """Peak, URA wants CFG OFF, the cloud keeps it ON: one CRITICAL page.
    Returns a fresh (c2, s2) restored from the persisted KV payload."""
    c.power = (16.0, 18.4, 0.0)
    set_cloud_cfg(c, clock, "on")
    for t in range(0, 2101, 300):
        at(c, clock, t)
        await strategy_tick(c, s, clock, False)
        set_cloud_cfg(c, clock, "on", at=clock.t + timedelta(seconds=2))
    assert [p["severity"] for p in pages(c)] == ["critical"]
    payload = json.loads(json.dumps(c._write_verifier.dump_records_for_persist()))
    assert payload["_episode_pages"][CFG]["first_page"] == "critical"
    at(c, clock, 2400)
    c2, s2 = make(clock, monkeypatch, soc=30, cmd=48, local=48, period="peak")
    c2._write_verifier.restore_records_from_persist(payload)
    return c2, s2


# ===========================================================================
# B-HIGH-1 — restored page state is closed out with no open episode
# ===========================================================================
@pytest.mark.asyncio
async def test_restart_write_landed_during_restart_gets_resolved_close(
    sh, clock, monkeypatch,
):
    """Review B repro: CRITICAL before the restart; the OFF lands while HA
    is down, so after boot `_result` dispatches nothing and no episode
    opens. The first verify sweep still sends the 'resolved' close, and the
    memory is cleared (a later failure pages fresh)."""
    c, s = sh(soc=30, cmd=48, local=48, period="peak")
    c2, s2 = await _critical_stuck_on_then_restart(c, s, clock, monkeypatch)
    c2.power = (0.1, 2.4, 0.0)
    set_cloud_cfg(c2, clock, "off")
    await strategy_tick(c2, s2, clock, False)      # live == desire: no send
    assert cfg_calls(c2) == []
    # Round 3 D3-HIGH-1: never "resolved" on the cloud switch alone; the
    # adopted episode's battery verdict closes it once the OFF window passes.
    assert pages(c2) == []
    for t in (2700, 3000):
        at(c2, clock, t)
        await sweep(c2, clock)
    ps = pages(c2)
    assert [(p["severity"], p.get("quiet", False), p["title"]) for p in ps] == [
        ("critical", True, "Charge from grid write resolved")]
    assert "landed" in ps[0]["message"]
    assert CFG not in c2._write_verifier._page_memory()
    # a second sweep sends nothing more
    await sweep(c2, clock)
    assert len(pages(c2)) == 1


@pytest.mark.asyncio
async def test_restart_desire_moved_gets_no_longer_needed_close(
    sh, clock, monkeypatch,
):
    """Restored OFF page; after boot the strategy wants ON (fresh desire)
    and the cloud reads ON, so nothing is sent: the restored page gets the
    'no longer needed' close and the memory is dropped."""
    c, s = sh(soc=30, cmd=48, local=48, period="peak")
    c2, s2 = await _critical_stuck_on_then_restart(c, s, clock, monkeypatch)
    set_cloud_cfg(c2, clock, "on")
    await strategy_tick(c2, s2, clock, True)
    assert cfg_calls(c2) == []
    ps = pages(c2)
    assert len(ps) == 1 and ps[0].get("quiet") is True
    assert "the earlier write is no longer needed" in ps[0]["message"]
    assert CFG not in c2._write_verifier._page_memory()


@pytest.mark.asyncio
async def test_restart_still_wanted_not_live_adopts_episode(
    sh, clock, monkeypatch,
):
    """Restored OFF page, still wanted, cloud still ON, and no dispatch yet
    (the sweep runs first): the page state is adopted into an episode (no
    second first page) that later sends its 'resolved' close."""
    c, s = sh(soc=30, cmd=48, local=48, period="peak")
    c2, s2 = await _critical_stuck_on_then_restart(c, s, clock, monkeypatch)
    set_cloud_cfg(c2, clock, "on")
    await sweep(c2, clock)
    assert ep(c2) is not None and ep(c2).value is False
    assert ep(c2).first_page == "critical"
    assert pages(c2) == []


# ===========================================================================
# D2-HIGH-1 — a resolved close never mutes a later failure
# ===========================================================================
@pytest.mark.asyncio
async def test_cfg_resolved_episode_not_persisted(sh, clock):
    """Review D CFG repro: ON never lands (HIGH), then lands ('resolved'
    close, episode stays open). A restart now persists NO page state, so the
    next night's failure pages its own first page."""
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (0.1, 2.4, 0.0)
    for t in range(0, 2101, 300):
        at(c, clock, t)
        await strategy_tick(c, s, clock, True)
    assert [p["severity"] for p in pages(c)] == ["high"]
    c.power = (16.1, 18.5, 0.0)
    set_cloud_cfg(c, clock, "on")
    for t in (2400, 2700):
        at(c, clock, t)
        await strategy_tick(c, s, clock, True)
    assert pages(c)[-1]["title"] == "Charge from grid write resolved"
    assert "_episode_pages" not in c._write_verifier.dump_records_for_persist()


@pytest.mark.asyncio
async def test_resolved_close_clears_page_memory(sh, clock):
    """A reserve episode closed 'landed' clears the memory: a new episode
    for the same value 60 s later inherits nothing."""
    c, s = sh(soc=30, cmd=48, local=30)
    wv = c._write_verifier
    await wv._maybe_fire_nm(RES, "t", "m", alert_type="pending_write_standdown")
    assert len(pages(c)) == 1
    c.local = 48
    refresh(c, clock)
    await wv._episode_cloud_confirms(RES)
    assert RES not in wv._page_memory()
    at(c, clock, 60)
    new = await wv._open_episode(RES, 48, clock.t, s)
    assert new.first_page is None


# ===========================================================================
# D2-MED-1 — a flipped command / desire drops the memory
# ===========================================================================
@pytest.mark.asyncio
async def test_flip_drops_page_memory_cfg(sh, clock):
    """ON expired unresolved (memory kept). The command flips to OFF: the
    next sweep drops the memory, so an ON episode 120 s later (inside the
    inherit gap) pages fresh."""
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (0.1, 2.4, 0.0)
    await send(c, clock, True)
    for t in range(300, 1801, 300):
        at(c, clock, t)
        await sweep(c, clock)
    wv = c._write_verifier
    at(c, clock, 2000)
    await wv._close_episode(ep(c), "expired", clock.t)
    assert CFG in wv._page_memory()
    s._last_charge_from_grid_command = False
    at(c, clock, 2060)
    await sweep(c, clock)
    assert CFG not in wv._page_memory()
    at(c, clock, 2120)
    new = await wv._open_episode(CFG, True, clock.t, s)
    assert new.first_page is None


@pytest.mark.asyncio
async def test_flip_drops_page_memory_reserve(sh, clock):
    """Reserve memory at 48; the command moves to 70 (outside the nudge
    band): the sweep drops it."""
    c, s = sh(soc=30, cmd=48, local=30)
    wv = c._write_verifier
    await wv._maybe_fire_nm(RES, "t", "m", alert_type="pending_write_standdown")
    await wv._close_episode(ep(c, RES), "expired", clock.t)
    assert RES in wv._page_memory()
    s._last_reserve_level = 70
    at(c, clock, 60)
    await sweep(c, clock)
    assert RES not in wv._page_memory()


# ===========================================================================
# B-MED-1 — an alert in the in-flight window does not supersede
# ===========================================================================
@pytest.mark.asyncio
async def test_inflight_alert_does_not_supersede_new_episode(sh, clock):
    """Ledger holds OFF (stamped at t0). The gate opens + sends the ON
    episode at +300; a routed alert arrives before the tap stamps the
    ledger: the brand-new episode is not superseded."""
    c, s = sh(soc=30, cmd=48, local=48)
    wv = c._write_verifier
    s._last_charge_from_grid_command = False
    s._last_charge_from_grid_command_at = clock.t
    at(c, clock, 300)
    assert await wv.cfg_resend_gate("switch.turn_on", CLOUD_CFG) is False
    opened = ep(c)
    assert opened.value is True
    await wv._maybe_fire_nm(CFG, "t", "m", alert_type="reverted")
    assert ep(c) is opened
    assert [x for x in _closes(c) if x["reason"] == "superseded"] == []


@pytest.mark.asyncio
async def test_newer_ledger_still_supersedes(sh, clock):
    """Control: a ledger change stamped AFTER the episode's last send (the
    CoordinatorManager path) still supersedes."""
    c, s = sh(soc=30, cmd=48, local=48)
    wv = c._write_verifier
    assert await wv.cfg_resend_gate("switch.turn_on", CLOUD_CFG) is False
    at(c, clock, 300)
    s._last_charge_from_grid_command = False
    s._last_charge_from_grid_command_at = clock.t
    await sweep(c, clock)
    assert ep(c) is None
    assert _closes(c)[-1]["reason"] == "superseded"


# ===========================================================================
# B-LOW-4 — a blind de-escalate send after the desire stamp is not dropped
# ===========================================================================
@pytest.mark.asyncio
async def test_blind_deescalate_off_not_superseded_by_older_desire(sh, clock):
    c, s = sh(soc=30, cmd=48, local=48)
    wv = c._write_verifier
    s._last_charge_from_grid_desired = True
    s._desired_stamped_at = clock.t
    at(c, clock, 60)
    assert await wv.cfg_resend_gate("switch.turn_off", CLOUD_CFG) is False
    opened = ep(c)
    at(c, clock, 120)
    await sweep(c, clock)
    assert ep(c) is opened


# ===========================================================================
# D2-LOW-1 — only URA's own nudge is the same desire
# ===========================================================================
@pytest.mark.asyncio
async def test_reserve_slider_move_by_one_is_new_desire(sh, clock):
    c, s = sh(soc=30, cmd=30, local=20)
    wv = c._write_verifier
    await wv._maybe_fire_nm(RES, "t", "m", alert_type="persistent_mismatch")
    assert ep(c, RES).value == 30
    s._last_reserve_level = 31                      # operator slider, no nudge
    at(c, clock, 60)
    await sweep(c, clock)
    assert _closes(c)[-1]["reason"] == "superseded"


@pytest.mark.asyncio
async def test_reserve_own_nudge_is_same_desire(sh, clock):
    c, s = sh(soc=30, cmd=30, local=20)
    wv = c._write_verifier
    await wv._maybe_fire_nm(RES, "t", "m", alert_type="persistent_mismatch")
    s._last_reserve_level = 31
    s._reserve_last_nudge_pair = (30, 31)           # URA's own nudge
    at(c, clock, 60)
    await sweep(c, clock)
    assert [x for x in _closes(c) if x["reason"] == "superseded"] == []


def test_nudge_pair_stamped_where_nudge_emitted(sh, clock, monkeypatch):
    """The battery stamps the pair at the nudge emission (real
    `_reserve_reference_decision` path is covered by the reserve-governor
    suites; here the stamp itself)."""
    from custom_components.universal_room_automation.domain_coordinators import (
        energy_write_verify as ewv,
    )
    s = SimpleNamespace(_reserve_last_nudge_pair=(50, 51))
    assert ewv._same_reserve_desire_tracked(50, 51, s) is True
    assert ewv._same_reserve_desire_tracked(51, 50, s) is True
    assert ewv._same_reserve_desire_tracked(30, 31, s) is False
    assert ewv._same_reserve_desire_tracked(30, 30, s) is True


# ===========================================================================
# D2-LOW-2 — expiry text is truthful
# ===========================================================================
def test_expiry_text_literals(monkeypatch):
    from custom_components.universal_room_automation.domain_coordinators import (
        energy_write_verify as ewv,
    )
    f = ewv.WriteVerifier._expiry_retry_text
    assert f() == ("; URA keeps re-sending it on a backoff (next in about "
                   "5 min, then up to hourly)")
    setk(monkeypatch, "DEFAULT_CFG_RESEND_BASE_S", 3600)
    assert f() == "; URA keeps trying hourly"
    setk(monkeypatch, "DEFAULT_CFG_RESEND_BASE_S", 0)
    assert f() == "; URA re-sends it every decision cycle"


# ===========================================================================
# D2-LOW-3 — cloud-only reserve evidence is capped at HIGH
# ===========================================================================
@pytest.mark.asyncio
async def test_reserve_cloud_only_revert_capped_high(sh, clock):
    """D2-LOW-3 trace anchor: S1 floor 60 (witness 20 at open). The local
    witness goes unavailable; a `reverted` (raised on the cloud oracle
    alone) re-grades stakes without a local reading and pages HIGH, never
    CRITICAL (`episode_stakes` S1 needs a local reading)."""
    c, s = sh(soc=30, cmd=60, local=20)
    s._last_inclement_decision = SimpleNamespace(
        preonset_floor=60, hold_depth="allow_discharge", reserve_floor=10)
    wv = c._write_verifier
    await wv._open_episode(RES, 60, clock.t, s)
    assert ep(c, RES).stakes == "S1"
    c.local = None
    refresh(c, clock)
    await wv._maybe_fire_nm(RES, "t", "m", alert_type="reverted")
    assert [p["severity"] for p in pages(c)] == ["high"]


@pytest.mark.asyncio
async def test_reserve_local_backed_revert_stays_critical(sh, clock):
    c, s = sh(soc=30, cmd=60, local=20)
    s._last_inclement_decision = SimpleNamespace(
        preonset_floor=60, hold_depth="allow_discharge", reserve_floor=10)
    await c._write_verifier._maybe_fire_nm(RES, "t", "m", alert_type="reverted")
    assert [p["severity"] for p in pages(c)] == ["critical"]


# ===========================================================================
# B-LOW-1 / B-LOW-2 — page queue ownership + teardown guard
# ===========================================================================
@pytest.mark.asyncio
async def test_concurrent_call_does_not_flush_cfg_close_early(sh, clock):
    """B-LOW-1: the CFG OFF value change supersedes a paged ON episode and
    queues its close. While the OFF `async_call` is in flight, a concurrent
    (load-shed style) service call finishes: it must not send that close;
    the close goes out only after the CFG write returns."""
    import asyncio
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (0.1, 2.4, 0.0)
    await send(c, clock, True)
    for t in range(300, 1801, 300):
        at(c, clock, t)
        await sweep(c, clock)
    assert [p["severity"] for p in pages(c)] == ["high"]
    orig = c.hass.services.async_call
    seen: list = []

    async def _svc(domain, svc, data, blocking=False):
        if data.get("entity_id") == CLOUD_CFG and svc == "turn_off":
            await c._execute_service_action({
                "service": "switch.turn_off", "target": "switch.garage_a",
                "data": {}})
            for _ in range(5):
                await asyncio.sleep(0)
            seen.append(len(pages(c)))
        return await orig(domain, svc, data, blocking=blocking)
    c.hass.services.async_call = _svc
    at(c, clock, 1900)
    await send(c, clock, False)
    assert seen == [1]                      # nothing sent during the await
    assert len(pages(c)) == 2               # the close went out afterwards


@pytest.mark.asyncio
async def test_no_page_task_after_cancel_all(sh, clock):
    c, s = sh(soc=30, cmd=48, local=48)
    wv = c._write_verifier
    wv.cancel_all()
    wv.flush_episode_pages([{"title": "x", "message": "m", "severity": "high",
                             "hazard_type": "envoy_write_episode",
                             "location": "battery"}])
    await _settle()
    assert pages(c) == []
    assert not wv.__dict__.get("_episode_page_tasks")


@pytest.mark.asyncio
async def test_reserve_evidence_path_slider_move_supersedes(sh, clock):
    """D2-LOW-1 on the evidence path: ledger 31 vs open episode 30 with no
    URA nudge → the routed alert supersedes and opens a 31 episode."""
    c, s = sh(soc=30, cmd=30, local=20)
    wv = c._write_verifier
    await wv._maybe_fire_nm(RES, "t", "m", alert_type="persistent_mismatch")
    s._last_reserve_level = 31
    await wv._maybe_fire_nm(RES, "t", "m", alert_type="persistent_mismatch")
    assert ep(c, RES).value == 31
    assert _closes(c)[-1]["reason"] == "superseded"


@pytest.mark.asyncio
async def test_inherited_superseded_memory_still_owes_close(sh, clock):
    """Decision 1: a same-value episode that inherits an unresolved
    SUPERSEDED memory (its 'no longer needed' close already sent) still
    sends its own 'resolved' close when it lands."""
    c, s = sh(soc=30, cmd=48, local=30)
    wv = c._write_verifier
    await wv._maybe_fire_nm(RES, "t", "m", alert_type="pending_write_standdown")
    await wv._close_episode(ep(c, RES), "superseded", clock.t)
    n = len(pages(c))
    at(c, clock, 60)
    new = await wv._open_episode(RES, 48, clock.t, s)
    assert new.first_page is not None
    c.local = 48
    refresh(c, clock)
    await wv._episode_cloud_confirms(RES)
    assert [p["title"] for p in pages(c)][n:] == ["Battery reserve write resolved"]


@pytest.mark.asyncio
async def test_page_tasks_reallowed_after_resetup_sweep(sh, clock):
    """B-LOW-2: teardown blocks page tasks; a live sweep (same verifier
    re-set up) re-allows them."""
    c, s = sh(soc=30, cmd=48, local=48)
    wv = c._write_verifier
    wv.cancel_all()
    await sweep(c, clock)
    wv.flush_episode_pages([{"title": "x", "message": "m", "severity": "high",
                             "hazard_type": "envoy_write_episode",
                             "location": "battery"}])
    await _settle()
    assert len(pages(c)) == 1
