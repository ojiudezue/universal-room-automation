"""NM alerts cycle 1 D7b: write-verification severity ladder.

D7a answered NO (AUDIT_envoy_write_verify_convergence.md): ladder only, no
settle timer. First divergence alert HIGH; the same surface still diverged
3600 s later -> one CRITICAL `persistent_mismatch`; the self-heal loop stays
CRITICAL.
"""
from __future__ import annotations

import test_energy_write_verification  # noqa: F401 — side-effect bootstrap

from datetime import timedelta

import pytest

from test_energy_write_verification import _FakeCoord, _set_state, hass  # noqa: F401
from test_energy_behavioral_write_verify import _Coord, _set  # noqa: F401

from custom_components.universal_room_automation.domain_coordinators import (
    energy_write_verify as ewv,
)


# EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 (v5.109.18): this file asserts the
# pre-cycle per-signal paging / re-send semantics, which the cycle keeps
# byte-identical at its kill knobs (INV-W6). Pin them; the new episode
# behaviour is tested in test_ec_write_resilience.py.
@pytest.fixture(autouse=True)
def _legacy_write_paging(monkeypatch):
    from _ec_write_episode_legacy import pin_legacy_write_paging
    pin_legacy_write_paging(monkeypatch)


CFG = "charge_from_grid"
ORACLE = "switch.oracle_cfg"


class _Clock:
    def __init__(self):
        self.now = ewv.dt_util.utcnow()

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(ewv.dt_util, "utcnow", c)
    return c


def _sweep_rig(hass, clock):
    coord = _FakeCoord(hass)
    coord._battery._entities["cloud_charge_from_grid_oracle"] = ORACLE
    _set_state(hass, ORACLE, "on")
    coord._battery._last_charge_from_grid_command = False
    coord._battery._last_charge_from_grid_command_at = clock.now - timedelta(hours=1)
    coord._battery._desired_stamped_at = clock.now
    v = ewv.WriteVerifier(hass, coord, verify_window_s=1)

    async def _emit(*a, **k):
        return None

    v._emit_anomaly = _emit
    _spy(v, coord)
    return v, coord


async def _sweep_at(v, coord, clock, offset_s):
    clock.now = clock.t0 + timedelta(seconds=offset_s)
    coord._battery._desired_stamped_at = clock.now
    await v._sweep_surface(coord._battery, CFG)


def _spy(v, coord):
    """Record (alert_type, severity) for every _maybe_fire_nm call that
    passes the real per-day latch (delegates to the real method)."""
    real = v._maybe_fire_nm
    coord._fired = []

    async def _wrapped(surface, title, message, alert_type="mismatch",
                       severity="critical", **kw):
        before = len(coord._nm_calls)
        await real(surface, title, message, alert_type=alert_type,
                   severity=severity, **kw)
        if len(coord._nm_calls) > before:
            coord._fired.append((alert_type, severity))

    v._maybe_fire_nm = _wrapped


def _sev(coord):
    return list(coord._fired)


@pytest.mark.asyncio
async def test_persistent_high_then_critical_same_day(hass, clock):
    v, coord = _sweep_rig(hass, clock)
    clock.t0 = clock.now
    await _sweep_at(v, coord, clock, 0)
    await _sweep_at(v, coord, clock, 3599)
    assert _sev(coord) == [("reverted", "high")]
    await _sweep_at(v, coord, clock, 3600)
    assert _sev(coord) == [("reverted", "high"),
                           ("persistent_mismatch", "critical")]
    await _sweep_at(v, coord, clock, 3700)   # same-day latch: once
    assert len(_sev(coord)) == 2


@pytest.mark.asyncio
async def test_match_clears_first_divergence(hass, clock):
    v, coord = _sweep_rig(hass, clock)
    clock.t0 = clock.now
    await _sweep_at(v, coord, clock, 0)
    _set_state(hass, ORACLE, "off")          # converged
    await _sweep_at(v, coord, clock, 60)
    assert CFG not in v._first_div_alert_at
    _set_state(hass, ORACLE, "on")           # diverged again, new episode
    await _sweep_at(v, coord, clock, 120)
    await _sweep_at(v, coord, clock, 3650)
    assert ("persistent_mismatch", "critical") not in _sev(coord)


@pytest.mark.asyncio
async def test_persistent_window_zero_never_escalates(hass, clock, monkeypatch):
    monkeypatch.setattr(ewv, "WRITE_VERIFY_NM_CRITICAL_AFTER_S", 0)
    v, coord = _sweep_rig(hass, clock)
    clock.t0 = clock.now
    for t in (0, 3600, 7200, 86000):
        await _sweep_at(v, coord, clock, t)
    assert [s for _, s in _sev(coord)] == ["high"]


@pytest.mark.asyncio
async def test_mismatch_check_is_high(hass):
    coord = _FakeCoord(hass)
    coord._battery._entities["cloud_charge_from_grid_oracle"] = ORACLE
    _set_state(hass, ORACLE, "on")
    v = ewv.WriteVerifier(hass, coord)

    async def _emit(*a, **k):
        return None

    v._emit_anomaly = _emit
    _spy(v, coord)
    await v._check(CFG, False, ewv.dt_util.utcnow())
    assert _sev(coord) == [("mismatch", "high")]


@pytest.mark.asyncio
async def test_self_heal_loop_critical(hass, monkeypatch):
    monkeypatch.setattr(ewv, "async_call_later", lambda h, s, cb: (lambda: None))
    coord = _Coord(hass)
    bat = coord._battery
    prev = bat._get_entity
    bat._get_entity = lambda key, default=None, *, role="read": (
        ORACLE if key == "cloud_charge_from_grid_oracle"
        else prev(key, default, role=role))
    v = ewv.WriteVerifier(hass, coord)
    seen = []

    async def _fire(surface, *, title, message, alert_type, severity="critical", **k):
        seen.append((alert_type, severity))

    async def _emit(*a, **k):
        return None

    v._emit_anomaly = _emit
    v._maybe_fire_nm = _fire
    _set(hass, ORACLE, "off", unit=None)
    for _ in range(4):
        await v.schedule(CFG, True)
    assert seen == [("self_heal_starvation", "critical")]
    v.cancel_all()


# Site table: every _maybe_fire_nm caller regraded by this cycle and its
# post-cycle severity. Sites not regraded keep their prior grade (open
# question in the build report).
SITE_TABLE = {
    "mismatch": "high",
    "reverted": "high",
    "persistent_mismatch": "critical",
}


@pytest.mark.asyncio
@pytest.mark.parametrize("alert_type,expected", sorted(SITE_TABLE.items()))
async def test_ladder_every_caller_site_mapped(hass, clock, alert_type, expected):
    if alert_type == "mismatch":
        coord = _FakeCoord(hass)
        coord._battery._entities["cloud_charge_from_grid_oracle"] = ORACLE
        _set_state(hass, ORACLE, "on")
        v = ewv.WriteVerifier(hass, coord)

        async def _emit(*a, **k):
            return None

        v._emit_anomaly = _emit
        _spy(v, coord)
        await v._check(CFG, False, ewv.dt_util.utcnow())
    else:
        v, coord = _sweep_rig(hass, clock)
        clock.t0 = clock.now
        await _sweep_at(v, coord, clock, 0)
        await _sweep_at(v, coord, clock, 3600)
    assert dict(_sev(coord))[alert_type] == expected


@pytest.mark.asyncio
async def test_persistent_pending_episode_guard(hass, clock):
    v, coord = _sweep_rig(hass, clock)
    clock.t0 = clock.now
    await _sweep_at(v, coord, clock, 0)
    v.is_pending_episode_active = lambda s: True
    await _sweep_at(v, coord, clock, 3700)
    assert ("persistent_mismatch", "critical") not in _sev(coord)


@pytest.mark.asyncio
async def test_persistent_first_seen_seeded_after_restart(hass, clock):
    """No first-divergence time (memory lost): the first coalesced sweep
    seeds it, escalation follows 3600 s after THAT sweep."""
    v, coord = _sweep_rig(hass, clock)
    clock.t0 = clock.now
    await _sweep_at(v, coord, clock, 0)
    v._first_div_alert_at.clear()
    await _sweep_at(v, coord, clock, 100)
    await _sweep_at(v, coord, clock, 3650)
    assert ("persistent_mismatch", "critical") not in _sev(coord)
    await _sweep_at(v, coord, clock, 3700)
    assert ("persistent_mismatch", "critical") in _sev(coord)


@pytest.mark.asyncio
async def test_mismatch_alert_starts_the_escalation_clock(hass, clock):
    v, coord = _sweep_rig(hass, clock)
    clock.t0 = clock.now
    await v._check(CFG, False, clock.now)          # mismatch at t0
    await _sweep_at(v, coord, clock, 10)           # reverted transition
    await _sweep_at(v, coord, clock, 3600)
    assert ("persistent_mismatch", "critical") in _sev(coord)


@pytest.mark.asyncio
async def test_cloud_write_leg_unavailable_is_high(hass, monkeypatch):
    monkeypatch.setattr(ewv, "async_call_later", lambda h, s, cb: (lambda: None))
    coord = _Coord(hass)
    bat = coord._battery
    prev = bat._get_entity
    bat._get_entity = lambda key, default=None, *, role="read": (
        ORACLE if key == "cloud_charge_from_grid_oracle"
        else prev(key, default, role=role))
    v = ewv.WriteVerifier(hass, coord)
    seen = []

    async def _fire(surface, *, title, message, alert_type, severity="critical", **k):
        seen.append((alert_type, severity))

    async def _emit(*a, **k):
        return None

    v._emit_anomaly = _emit
    v._maybe_fire_nm = _fire
    _set(hass, ORACLE, "unavailable", unit=None)
    for _ in range(3):
        await v.schedule(CFG, True)
    assert seen == [("cloud_write_leg_unavailable", "high")]
    v.cancel_all()
