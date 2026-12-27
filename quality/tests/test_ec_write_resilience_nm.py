"""EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 (v5.109.18) — the two NM hooks.

D2 `summary_only` on `async_notify` (landed-late summary line, no push) and the
`envoy_write_episode` no-repeat hazard (operator 2026-12-25 "Page once. Page
when resolved"). Drives the REAL NotificationManager over the real DB schema
(nm_cycle1_harness) and the real repeat chain (test_nm_repeat_home_cap rig).
"""
from __future__ import annotations

import sys

import pytest

from conftest_db import real_schema_db  # noqa: F401
from test_nm_no_channel_fired import _naive_nm_clock  # noqa: F401
from nm_cycle1_harness import (
    OJI, Severity, audit, build, held, live_cfg, notify, person,
)
from test_nm_repeat_home_cap import _Rig  # noqa: E402

from custom_components.universal_room_automation.domain_coordinators import (
    notification_manager as nm_mod,
)
from custom_components.universal_room_automation.domain_coordinators.notification_manager import (
    AlertState,
)

HAZ = "envoy_write_episode"
SKIP = "repeat_skipped_one_per_episode"
_EC_KEY = (
    "custom_components.universal_room_automation.domain_coordinators.energy_const"
)


def _setk(monkeypatch, name, value):
    from custom_components.universal_room_automation.domain_coordinators import (
        energy_const as ec,
    )
    mods = {id(ec): ec}
    m = sys.modules.get(_EC_KEY)
    if m is not None:
        mods[id(m)] = m
    for mod in mods.values():
        monkeypatch.setattr(mod, name, value)


# ---------------------------------------------------------------- summary_only

@pytest.mark.asyncio
async def test_nm_summary_only_outside_quiet_hours(real_schema_db):
    """Outside quiet hours a HIGH with summary_only=True sends NOTHING and
    holds exactly one summary row (+ one held audit row) for the recipient."""
    nm, db, sends = build(real_schema_db, live_cfg([person()]), quiet=False)
    ok = await notify(nm, HAZ, Severity.HIGH, "late", summary_only=True)
    assert ok is True
    assert sends.calls == []
    assert [r["severity"] for r in held(real_schema_db, OJI)] == ["HIGH"]
    assert [a["bucket_outcome"] for a in audit(real_schema_db)] == [
        "held_for_summary"
    ]


@pytest.mark.asyncio
async def test_nm_summary_only_default_byte_identical(real_schema_db):
    """summary_only omitted (default False): the same HIGH outside quiet hours
    is delivered (a send happens) and nothing is held."""
    nm, db, sends = build(real_schema_db, live_cfg([person()]), quiet=False)
    await notify(nm, HAZ, Severity.HIGH, "now")
    assert sends.calls != []
    assert held(real_schema_db, OJI) == []


@pytest.mark.asyncio
async def test_nm_summary_only_respects_hold_kill_switch(real_schema_db, monkeypatch):
    """The hook reuses `_queue_summary_row`, so its guards apply: with the
    hold kill switch off nothing is held and still nothing is pushed."""
    monkeypatch.setattr(nm_mod, "NM_HOLD_FOR_SUMMARY_ENABLED", False)
    nm, db, sends = build(real_schema_db, live_cfg([person()]), quiet=False)
    assert await notify(nm, HAZ, Severity.HIGH, "late", summary_only=True) is False
    assert sends.calls == []
    assert held(real_schema_db, OJI) == []


# ---------------------------------------------------------------- no-repeat

@pytest.fixture
def repeat_all(monkeypatch):
    """Exercise the repeat engine for a non-life-safety CRITICAL (its own
    kill switches), as test_nm_exterior_person_no_repeat does."""
    monkeypatch.setattr(nm_mod, "NM_REPEAT_LIFE_SAFETY_ONLY", False)
    monkeypatch.setattr(nm_mod, "NM_HOME_AWAKE_STATES", frozenset())


@pytest.mark.asyncio
async def test_episode_s1_no_repeat(monkeypatch, repeat_all):
    """An envoy_write_episode CRITICAL takes the slot, starts no repeat chain,
    ends ack-equivalent (COOLDOWN) with one skip row."""
    rig = _Rig(monkeypatch, "away")
    await rig.arm(HAZ)
    skipped = rig.rows(SKIP)
    assert len(skipped) == 1
    assert rig.nm.alert_state == AlertState.COOLDOWN
    assert rig.nm._repeat_unsub is None
    assert 300 not in rig.delays


@pytest.mark.asyncio
async def test_episode_s1_repeat_opt_in_restores_engine(monkeypatch, repeat_all):
    """WRITE_EPISODE_S1_REPEAT_UNTIL_ACK=True: today's repeat engine."""
    _setk(monkeypatch, "WRITE_EPISODE_S1_REPEAT_UNTIL_ACK", True)
    rig = _Rig(monkeypatch, "away")
    await rig.arm(HAZ)
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.rows(SKIP) == []


@pytest.mark.asyncio
async def test_episode_no_repeat_caps_restored_repeating_slot(monkeypatch, repeat_all):
    """A REPEATING envoy_write_episode slot (e.g. restored from before the
    ship) is capped at its next repeat tick, before any send."""
    _setk(monkeypatch, "WRITE_EPISODE_S1_REPEAT_UNTIL_ACK", True)
    rig = _Rig(monkeypatch, "away")
    await rig.arm(HAZ)
    assert rig.nm.alert_state == AlertState.REPEATING
    _setk(monkeypatch, "WRITE_EPISODE_S1_REPEAT_UNTIL_ACK", False)
    rig.nm._send_pushover.reset_mock()
    await rig.nm._repeat_alert()
    assert rig.resends() == 0
    assert len(rig.rows(SKIP)) == 1


@pytest.mark.asyncio
async def test_other_hazard_still_repeats(monkeypatch, repeat_all):
    rig = _Rig(monkeypatch, "away")
    await rig.arm("intruder")
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.rows(SKIP) == []


@pytest.mark.asyncio
async def test_nm_summary_only_honours_explicit_stop(real_schema_db, monkeypatch):
    """v5.109.18 fix-up (Review C NM2b): a recipient whose routing sends this
    alert nowhere (`_v1_explicit_stop`) gets no summary row, and nothing is
    pushed."""
    nm, db, sends = build(real_schema_db, live_cfg([person()]), quiet=False)
    monkeypatch.setattr(nm, "_v1_explicit_stop", lambda *a, **k: True)
    assert await notify(nm, HAZ, Severity.HIGH, "late", summary_only=True) is False
    assert sends.calls == []
    assert held(real_schema_db, OJI) == []
