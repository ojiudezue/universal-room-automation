"""EC-EVSE-HOLD-RESERVE-RESEND-1 — EVSE-hold overlay send/skip gate.

Plan: docs/planning/PLANNING_evse_hold_reserve_append_dedupe.md. Tier 3.
Drives the REAL `EnergyCoordinator._apply_evse_battery_hold`, the REAL
`BatteryStrategy._reserve_action` / `_reserve_reference_decision`, the REAL
dispatch chokepoint + tap and the REAL `WriteVerifier` through the shared
governor harness (only the HA bus, registry, NM and DB are faked).

Invariants (plan §2):
  INV-H1 every overlay reserve action carries exactly H; ledger == H after
         every non-stand-down tick (send OR skip).
  INV-H2 corrections never suppressed (local >= 2 from H, cloud None/far
         with no trusted local, rule L, first tick after boot).
  INV-H3 unchanged H + readable reference within deadband → no dispatch
         after the post-boot send (heartbeat 0).
Oracles are hardcoded plan values; boundaries are literals.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from _reserve_governor_harness import RESERVE_WRITE_EID, _settle
from test_ec_reserve_oracle_phase2 import (  # noqa: F401 — fixtures
    SURFACE,
    anomalies,
    clock,
    refresh,
    reg,
    set_cloud,
    set_local,
    set_values,
    setk,
    sh,
)

from custom_components.universal_room_automation.domain_coordinators import (
    energy_const as ec,
)
from custom_components.universal_room_automation.domain_coordinators.energy_battery import (
    _nudge_value,
)


def _hold(c, h):
    c._evse_hold_soc = h
    c._evse_battery_hold_active = True


def _vals(d):
    return [a["data"]["value"] for a in d["actions"]
            if a.get("target") == RESERVE_WRITE_EID]


def _append(c, s, *, desired):
    """Append leg (E4): no strategy reserve action this tick."""
    s._last_reserve_level_desired = desired
    return c._apply_evse_battery_hold(
        {"actions": [], "reason": "t", "charge_from_grid": False, "soc": 98})


def _inplace(c, existing):
    """In-place leg (E3): the strategy emitted `existing` this tick."""
    a = {"service": "number.set_value", "target": RESERVE_WRITE_EID,
         "data": {"value": existing}}
    return c._apply_evse_battery_hold(
        {"actions": [a], "reason": "t", "charge_from_grid": False, "soc": 98})


def _booted(c):
    c._evse_overlay_booted_send_done = True


async def _real_tick(c, s, clock, desire, at):
    """One real timer-path tick: strategy decision → overlay → dispatch."""
    clock.t = c.t0 + timedelta(seconds=at)
    refresh(c, clock)
    _, a = s._reserve_action(desire)
    d = {"actions": [a] if a else [], "reason": "t",
         "charge_from_grid": False, "soc": 98}
    d = c._apply_evse_battery_hold(d)
    await c._execute_breaker_safe_dispatch(d, "mid_peak")
    await _settle()
    return d


# ---------------------------------------------------------------------------
# Acceptance rows
# ---------------------------------------------------------------------------
def test_skip_when_local_holds_value(sh):
    c, s = sh(soc=98, cloud=60, local=60)
    _hold(c, 60)
    assert _vals(_append(c, s, desired=60)) == [60]      # post-boot send
    s._last_reserve_level = 33
    assert _vals(_append(c, s, desired=60)) == []        # skip
    assert s._last_reserve_level == 60


def test_raise_never_suppressed_local_below(sh, clock):
    c, s = sh(soc=98, cloud=60, local=58)                # cloud lies "60"
    _hold(c, 60)
    _booted(c)
    assert _vals(_append(c, s, desired=60)) == [60]      # H-2 → send
    # A fresh same-value attempt never gates a deadband-sized raise.
    s._reserve_last_attempt_value = 60
    s._reserve_last_attempt_at = clock.t
    assert _vals(_append(c, s, desired=60)) == [60]
    set_local(c, clock, 59)
    assert _vals(_append(c, s, desired=60)) == []        # H-1, in gap → skip


def test_verifier_none_cloud_none_sends(sh, clock):
    c, s = sh(soc=98, cloud="unavailable", local=60)
    c._write_verifier = None
    _hold(c, 60)
    _booted(c)
    assert _vals(_append(c, s, desired=60)) == [60]
    assert s._last_reserve_level == 60


def test_verifier_none_cloud_equal_skips(sh):
    c, s = sh(soc=98, cloud=60, local=60)
    c._write_verifier = None
    _hold(c, 60)
    assert _vals(_append(c, s, desired=60)) == [60]      # post-boot send
    assert _vals(_append(c, s, desired=60)) == []        # rule C skip
    assert s._last_reserve_level == 60


def test_post_boot_one_shot_send(sh):
    c, s = sh(soc=98, cloud=60, local=60)
    _hold(c, 60)
    assert getattr(c, "_evse_overlay_booted_send_done", False) is False
    assert _vals(_append(c, s, desired=60)) == [60]
    assert c._evse_overlay_booted_send_done is True
    assert _vals(_append(c, s, desired=60)) == []
    assert _vals(_inplace(c, 50)) == []                  # flag is shared


def test_stale_cloud_untrusted_local_sends_every_tick(sh):
    """12-16 shape (accepted, out of INV-H3 scope): local unavailable, cloud
    10, hold 48 → the overlay sends 48 on every one of 12 ticks."""
    c, s = sh(soc=98, cloud=10, local=None)
    _hold(c, 48)
    _booted(c)
    for _ in range(12):
        assert _vals(_append(c, s, desired=10)) == [48]


@pytest.mark.asyncio
async def test_inplace_leg_skip_when_hold_above_desire(sh, clock):
    """E3 repro: desire 20, hold 45, local 45 → one send, then no reserve
    action on later ticks (strategy re-emits 20 every tick; overlay drops
    it); ledger 45."""
    c, s = sh(soc=98, cloud=45, local=45)
    _hold(c, 45)
    for i in range(4):
        d = await _real_tick(c, s, clock, 20, at=300 * i)
        if i == 0:
            assert _vals(d) == [45]
        else:
            assert _vals(d) == []
        assert s._last_reserve_level == 45
    assert set_values(c) == [45]


def test_overlay_does_not_move_nudge_clock(sh):
    """Raise with cloud == H: the decision would nudge and stamp the nudge
    clock. The overlay emits H (never the nudge) and restores the clock, so
    a strategy raise right after still nudges."""
    c, s = sh(soc=98, cloud=60, local=50)
    _hold(c, 60)
    _booted(c)
    s._reserve_last_nudge_at = None
    s._reserve_last_nudge_pair = None
    assert _vals(_append(c, s, desired=60)) == [60]
    assert s._reserve_last_nudge_at is None
    # v5.109.18 round 2 D2-LOW-1: nor the nudge pair (overlay never nudges).
    assert s._reserve_last_nudge_pair is None
    _, a = s._reserve_action(60)
    assert a["data"]["value"] == _nudge_value(60)
    # ...while the strategy's own nudge records the pair it applied.
    assert s._reserve_last_nudge_pair == (60, 61)


def test_hold_100_never_emits_99(sh):
    c, s = sh(soc=98, cloud=100, local=97)
    _hold(c, 100)
    _booted(c)
    assert _vals(_append(c, s, desired=100)) == [100]
    assert _vals(_inplace(c, 100)) == [100]


def test_standdown_still_first(sh, clock):
    c, s = sh(soc=98, cloud=10, local=10)
    _hold(c, 60)
    wv = c._write_verifier
    wv._pending_standdown_at[SURFACE] = clock.t
    wv._pending_standdown_value[SURFACE] = 60
    s._last_reserve_level = 33
    assert _vals(_append(c, s, desired=60)) == []
    assert _vals(_inplace(c, 20)) == []
    assert s._last_reserve_level == 33                   # no stamp
    assert getattr(c, "_evse_overlay_booted_send_done", False) is False


@pytest.mark.parametrize("leg", ["append", "inplace"])
def test_skip_still_stamps_ledger_both_legs(sh, clock, leg):
    c, s = sh(soc=98, cloud=45, local=45)
    _hold(c, 45)
    _booted(c)
    s._last_reserve_level = 20
    t_old = clock.t - timedelta(hours=1)
    s._last_reserve_level_at = t_old
    d = _append(c, s, desired=20) if leg == "append" else _inplace(c, 20)
    assert _vals(d) == []
    assert s._last_reserve_level == 45
    assert s._last_reserve_level_at == clock.t           # real move → re-anchor
    # Same value again: anchor does not move.
    clock.t = clock.t + timedelta(minutes=5)
    d = _append(c, s, desired=20) if leg == "append" else _inplace(c, 20)
    assert _vals(d) == [] and s._last_reserve_level == 45
    assert s._last_reserve_level_at == clock.t - timedelta(minutes=5)


@pytest.mark.parametrize("bad", ["none", "one_tuple", "raises", "absent"])
def test_fail_open_bad_decision_result(sh, bad):
    c, s = sh(soc=98, cloud=60, local=60)
    _hold(c, 60)
    _booted(c)
    assert _vals(_append(c, s, desired=60)) == []        # control: skips

    def _raise(*a, **k):
        raise RuntimeError("boom")
    s._reserve_reference_decision = {
        "none": lambda *a: None,
        "one_tuple": lambda *a: (False,),
        "raises": _raise,
        "absent": None,
    }[bad]
    assert _vals(_append(c, s, desired=60)) == [60]
    assert _vals(_inplace(c, 60)) == [60]


@pytest.mark.parametrize("hb,age,att,send", [
    (3600, 3601, 60, True),
    (3600, 3600, 60, True),
    (3600, 3599, 60, False),
    (3600, 10, 55, True),       # last attempt was not H
    (0, 3601, 60, False),
    (-1, 99999, 60, False),
])
def test_heartbeat_interval_boundaries(sh, clock, monkeypatch, hb, age, att, send):
    c, s = sh(soc=98, cloud=60, local=60)
    _hold(c, 60)
    _booted(c)
    setk(monkeypatch, "EVSE_HOLD_RESERVE_REFRESH_S", hb)
    s._reserve_last_attempt_value = att
    s._reserve_last_attempt_at = clock.t - timedelta(seconds=age)
    assert _vals(_append(c, s, desired=60)) == ([60] if send else [])


def test_refresh_default_is_zero():
    assert ec.EVSE_HOLD_RESERVE_REFRESH_S == 0


@pytest.mark.asyncio
async def test_reversion_sweep_no_false_revert_after_skip(sh, clock):
    """Skip ticks keep the ledger at H, so the reversion sweep (cloud 45)
    sees a match — no write_reverted."""
    c, s = sh(soc=98, cloud=45, local=45)
    _hold(c, 45)
    for i in range(3):
        await _real_tick(c, s, clock, 20, at=300 * i)
    s._last_reserve_level = 20                           # stale ledger
    clock.t = c.t0 + timedelta(seconds=900)
    await _real_tick(c, s, clock, 20, at=900)            # skip tick
    assert s._last_reserve_level == 45
    s._last_reserve_level_at = clock.t - timedelta(hours=2)
    clock.t = c.t0 + timedelta(seconds=1200)
    refresh(c, clock)
    await c._write_verifier._sweep_surface(s, SURFACE)
    assert anomalies(c, "write_reverted") == []


@pytest.mark.asyncio
async def test_hour_of_ticks_at_most_one_dispatch(sh, clock):
    """12 ticks (one hour) through the real tap, trusted local at the hold:
    exactly the post-boot dispatch, one churn stamp."""
    c, s = sh(soc=98, cloud=60, local=60)
    _hold(c, 60)
    for i in range(12):
        await _real_tick(c, s, clock, 60, at=300 * i)
        assert s._last_reserve_level == 60
    assert set_values(c) == [60]
    assert len(c._write_verifier._dispatch_stamps.get(SURFACE, [])) <= 1


# ---------------------------------------------------------------------------
# D2 config extremes / combinatorics
# ---------------------------------------------------------------------------
def _clip(v):
    return max(0, min(100, v))


@pytest.mark.parametrize("leg", ["append", "inplace"])
@pytest.mark.parametrize("hold", [5, 50, 100])
@pytest.mark.parametrize("other", ["none", "below", "above"])
@pytest.mark.parametrize("dp", ["none", "top"])
def test_extremes_h1_h2(sh, clock, leg, hold, other, dp):
    o = {"none": None, "below": _clip(hold - 3), "above": _clip(hold + 3)}[other]
    if leg == "inplace" and o is None:
        o = hold                                          # action must carry a value
    dp_v = None if dp == "none" else 100
    # Independent oracle: H = max of every present contributor.
    expect = max(v for v in (hold, o, dp_v) if v is not None)
    c, s = sh(soc=98, cloud=0, local=_clip(expect - 5))
    _hold(c, hold)
    c._dp_decision_soc = dp_v
    _booted(c)
    s._last_reserve_level = o if leg == "append" else None
    passthrough = leg == "inplace" and o == expect        # overlay did not raise
    d = _append(c, s, desired=o) if leg == "append" else _inplace(c, o)
    # H2: local >= 2 below H → send exactly H (H1).
    assert _vals(d) == [expect]
    assert s._last_reserve_level == (None if passthrough else expect)
    # H3: local at H → skip, ledger still H (pass-through: untouched).
    set_local(c, clock, expect)
    set_cloud(c, clock, expect)
    d = _append(c, s, desired=o) if leg == "append" else _inplace(c, o)
    assert _vals(d) == ([expect] if passthrough else [])
    assert s._last_reserve_level == (None if passthrough else expect)


@pytest.mark.parametrize("local,send", [(59, False), (58, True), (57, True)])
def test_floor_above_target_inversion(sh, clock, local, send):
    """target 30, tick floor 60, hold 45 → H 60 on either leg."""
    c, s = sh(soc=98, cloud=60, local=local)
    _hold(c, 45)
    _booted(c)
    s._tick_reserve_floor = 60
    s._reserve_last_attempt_value = 60                    # H-1 in the gap
    s._reserve_last_attempt_at = clock.t
    _, a = s._reserve_action(30)
    assert s._last_reserve_level_desired == 60
    d = {"actions": [a] if a else [], "reason": "t",
         "charge_from_grid": False, "soc": 98}
    # E3 passes the strategy's own (possibly nudged, cloud == 60 → 61)
    # value through its max(); the overlay itself never nudges.
    h = max(a["data"]["value"], 45) if a else 60
    d = c._apply_evse_battery_hold(d)
    assert _vals(d) == ([h] if send else [])
    assert h in (60, _nudge_value(60))
    # A strategy action already >= hold passes through (no overlay stamp);
    # the append leg (no strategy action) stamps H.
    assert s._last_reserve_level == (h if a is None else None)


@pytest.mark.parametrize("cloud,send", [(48, False), (10, True)])
def test_low_soc_guard_untrusted_local_uses_cloud(sh, cloud, send):
    """soc 50, H 48, local 50 → low-SOC guard → rule C on the cloud."""
    c, s = sh(soc=50, cloud=cloud, local=50)
    _hold(c, 48)
    _booted(c)
    assert _vals(_append(c, s, desired=48)) == ([48] if send else [])


def test_stale_cloud_equal_while_local_below_sends(sh):
    """cloud reads H while trusted local is H-5 → local wins → send."""
    c, s = sh(soc=98, cloud=60, local=55)
    _hold(c, 60)
    _booted(c)
    assert _vals(_append(c, s, desired=60)) == [60]


def test_boot_verifier_none_desired_none_ledger_restored(sh):
    c, s = sh(soc=98, cloud=70, local=70)
    c._write_verifier = None
    _hold(c, 45)
    s._last_reserve_level = 70                            # restored ledger
    assert _vals(_append(c, s, desired=None)) == [70]     # boot send of H
    assert _vals(_append(c, s, desired=None)) == []


@pytest.mark.parametrize("age,send", [(899, False), (901, True)])
def test_rule_g_edge(sh, clock, age, send):
    """Lowering correction (local 70 above H 60) is gap-gated by rule G."""
    c, s = sh(soc=98, cloud=70, local=70)
    _hold(c, 60)
    _booted(c)
    s._reserve_last_attempt_value = 60
    s._reserve_last_attempt_at = clock.t - timedelta(seconds=age)
    assert _vals(_append(c, s, desired=60)) == ([60] if send else [])


@pytest.mark.parametrize("cloud,send", [(60, False), (10, True)])
def test_kill_local_witness(sh, monkeypatch, cloud, send):
    c, s = sh(soc=98, cloud=cloud, local=60)
    setk(monkeypatch, "RESERVE_LOCAL_WITNESS_ENABLED", False)
    _hold(c, 60)
    _booted(c)
    assert _vals(_append(c, s, desired=60)) == ([60] if send else [])


@pytest.mark.parametrize("ledger_send,send", [(True, True), (False, False)])
def test_kill_ledger_send_rule_l(sh, monkeypatch, ledger_send, send):
    """Verifier None, cloud == H, landed 30 far from H → rule L sends only
    when the ledger-send switch is on."""
    c, s = sh(soc=98, cloud=60, local=60)
    setk(monkeypatch, "RESERVE_LEDGER_SEND_ENABLED", ledger_send)
    c._write_verifier = None
    _hold(c, 60)
    _booted(c)
    s._reserve_last_ok_value = 30
    assert _vals(_append(c, s, desired=60)) == ([60] if send else [])


def test_kill_nudge_switch_value_still_h(sh, monkeypatch):
    c, s = sh(soc=98, cloud=60, local=50)
    setk(monkeypatch, "RESERVE_SAME_VALUE_NUDGE_ENABLED", False)
    _hold(c, 60)
    _booted(c)
    assert _vals(_append(c, s, desired=60)) == [60]


def test_kill_resend_gap_zero(sh, clock, monkeypatch):
    c, s = sh(soc=98, cloud=70, local=70)
    setk(monkeypatch, "RESERVE_RESEND_MIN_GAP_S", 0)
    _hold(c, 60)
    _booted(c)
    s._reserve_last_attempt_value = 60
    s._reserve_last_attempt_at = clock.t - timedelta(seconds=10)
    assert _vals(_append(c, s, desired=60)) == [60]


# ---------------------------------------------------------------------------
# Fix-up round (reviews A/B/C/D)
# ---------------------------------------------------------------------------
def _inplace_raw(c, existing):
    a = {"service": "number.set_value", "target": RESERVE_WRITE_EID,
         "data": {"value": existing}}
    d = c._apply_evse_battery_hold(
        {"actions": [a], "reason": "t", "charge_from_grid": False, "soc": 98})
    return a, d


@pytest.mark.parametrize("hold,existing,cloud,local", [
    (25, 30, 80, 30),     # (a) blind release 30 (witness_reference=False)
    (45, 51, 50, 52),     # (b) strategy nudge of T 50
    (50, 99, 100, 98),    # (c) A's repro: desire 100 → nudge 99 kept
])
def test_inplace_passthrough_when_overlay_did_not_raise(
    sh, hold, existing, cloud, local,
):
    c, s = sh(soc=98, cloud=cloud, local=local)
    _hold(c, hold)
    _booted(c)
    s._last_reserve_level = 77
    a, d = _inplace_raw(c, existing)
    assert [x for x in d["actions"] if x.get("target") == RESERVE_WRITE_EID] == [a]
    assert d["actions"][0] is a                           # byte-identical
    assert s._last_reserve_level == 77                    # no overlay stamp


def test_below_h_within_deadband_rate_limited(sh, clock):
    """D-LOW-1: trusted local 59 under H 60 (last_ok 59) → send, skip inside
    900 s of the same-value attempt, send again at 900 s."""
    c, s = sh(soc=98, cloud=60, local=59)
    _hold(c, 60)
    _booted(c)
    s._reserve_last_ok_value = 59
    assert _vals(_append(c, s, desired=60)) == [60]
    s._reserve_last_attempt_value = 60
    s._reserve_last_attempt_at = clock.t
    t0 = clock.t
    clock.t = t0 + timedelta(seconds=899)
    assert _vals(_append(c, s, desired=60)) == []
    clock.t = t0 + timedelta(seconds=900)
    assert _vals(_append(c, s, desired=60)) == [60]
    # A different last attempt is not gated.
    clock.t = t0 + timedelta(seconds=10)
    s._reserve_last_attempt_value = 55
    assert _vals(_append(c, s, desired=60)) == [60]


def test_below_h_uses_cloud_when_no_trusted_local(sh, clock):
    c, s = sh(soc=98, cloud=59, local=None)
    _hold(c, 60)
    _booted(c)
    assert _vals(_append(c, s, desired=60)) == [60]
    s._reserve_last_attempt_value = 60
    s._reserve_last_attempt_at = clock.t
    assert _vals(_append(c, s, desired=60)) == []
    set_cloud(c, clock, 61)                               # above H: no raise
    s._reserve_last_attempt_at = None
    assert _vals(_append(c, s, desired=60)) == []


@pytest.mark.asyncio
async def test_below_h_stuck_hour_bounded_under_churn_alarm(sh, clock):
    """Hardware stuck at H-1 for an hour of 5-min ticks through the real tap:
    <= 4 dispatches, no churn alarm."""
    c, s = sh(soc=98, cloud=60, local=59)
    _hold(c, 60)
    for i in range(12):
        await _real_tick(c, s, clock, 60, at=300 * i)
    n = len(set_values(c))
    assert 1 <= n <= 4, set_values(c)
    assert anomalies(c, "battery_write_churn") == []


def test_observation_mode_does_not_consume_boot_send(sh):
    c, s = sh(soc=98, cloud=60, local=60)
    _hold(c, 60)
    c._observation_mode = True
    assert _vals(_append(c, s, desired=60)) == [60]
    assert getattr(c, "_evse_overlay_booted_send_done", False) is False
    c._observation_mode = False
    assert _vals(_append(c, s, desired=60)) == [60]
    assert c._evse_overlay_booted_send_done is True
    assert _vals(_append(c, s, desired=60)) == []


def test_booted_flag_production_default_false():
    """Runs the REAL EnergyCoordinator.__init__ (not the harness shell)."""
    from unittest.mock import MagicMock

    from _reserve_governor_harness import EnergyCoordinator
    hass = MagicMock()
    hass.data = {}
    hass.config_entries.async_entries = lambda *_a, **_k: []
    c = EnergyCoordinator(
        hass=hass, reserve_soc=20, decision_interval=10,
        entity_config={}, tou_engine=MagicMock(name="tou_engine"),
    )
    assert c.__dict__["_evse_overlay_booted_send_done"] is False


def test_heartbeat_except_path_fails_open(sh, monkeypatch):
    c, s = sh(soc=98, cloud=60, local=60)
    _hold(c, 60)
    _booted(c)
    setk(monkeypatch, "EVSE_HOLD_RESERVE_REFRESH_S", 3600)
    s._reserve_last_attempt_value = 60
    s._reserve_last_attempt_at = "not-a-datetime"
    assert _vals(_append(c, s, desired=60)) == [60]
