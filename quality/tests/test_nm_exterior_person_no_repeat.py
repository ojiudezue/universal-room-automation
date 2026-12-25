"""PERIMETER-ALERT-STORM-AWAY-1 D3: an exterior_person CRITICAL takes the ack
slot but starts no repeat chain.

Drives the real NotificationManager chain (async_notify -> _enter_alerting
-> _cap_repeat_home / _schedule_repeat -> _repeat_alert) with the fake clock
and DB from test_nm_repeat_home_cap. Measured baseline: 194 `[audit]` repeat
rows / 7 days for exterior_person, all four channels.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from test_nm_repeat_home_cap import T0, _FakeDB, _Rig  # noqa: E402

from custom_components.universal_room_automation.domain_coordinators import (
    notification_manager as nm_mod,
)
from custom_components.universal_room_automation.domain_coordinators.notification_manager import (
    AlertState,
)
from custom_components.universal_room_automation.domain_coordinators.base import Severity

SKIP = "repeat_skipped_one_per_visit"



@pytest.fixture(autouse=True)
def _nm_cycle1_repeat_all_criticals(monkeypatch):
    """NM alerts cycle 1 D3: these tests cover the repeat engine for
    non-life-safety CRITICALs, which now runs only under the kill switch
    NM_REPEAT_LIFE_SAFETY_ONLY=False (pre-cycle). Scoped, auto-restored."""
    from custom_components.universal_room_automation.domain_coordinators import (
        notification_manager as _nm_c1,
    )
    monkeypatch.setattr(_nm_c1, "NM_REPEAT_LIFE_SAFETY_ONLY", False)
    # D4 home-awake one-quiet-push off too (its kill switch): these rigs
    # page security hazards in home states to exercise the repeat engine.
    monkeypatch.setattr(_nm_c1, "NM_HOME_AWAKE_STATES", frozenset())
    yield

@pytest.fixture(autouse=True)
def _gate_on(monkeypatch):
    # Literal (not the imported constant) so a mutation of the shipped
    # default cannot move this test with it.
    monkeypatch.setattr(nm_mod, "PERIMETER_VISIT_GAP_S", 900)


@pytest.mark.asyncio
async def test_exterior_person_starts_no_repeat(monkeypatch):
    rig = _Rig(monkeypatch, "away")
    await rig.arm("exterior_person")
    skipped = rig.rows(SKIP)
    assert len(skipped) == 1
    assert skipped[0]["acknowledged"] == 1
    assert skipped[0]["bucket_outcome"] == SKIP
    # ack-equivalent end state: COOLDOWN (exterior_person 10 min), rows acked
    assert rig.nm.alert_state == AlertState.COOLDOWN
    assert rig.db.acked is True
    assert rig.nm._repeat_unsub is None
    assert 300 not in rig.delays  # no repeat timer was ever scheduled
    # an hour of stray ticks sends nothing and writes no repeat row
    for s in range(300, 3900, 300):
        rig.now[0] = T0 + timedelta(seconds=s)
        await rig.nm._repeat_alert()
    assert rig.resends() == 0
    assert rig.rows("repeat") == []


@pytest.mark.asyncio
async def test_first_send_keeps_critical_sound(monkeypatch):
    rig = _Rig(monkeypatch, "away")
    await rig.nm.async_notify(
        "perimeter_alert", Severity.CRITICAL, "Perimeter Alert",
        "Person on porch", hazard_type="exterior_person", location="front_yard",
    )
    rig.nm._send_pushover.assert_awaited_once()
    call = rig.nm._send_pushover.await_args
    assert call.args[2] == Severity.CRITICAL
    assert call.kwargs.get("quiet") is False
    page_rows = [r for r in rig.db.rows
                 if r.get("channel") == "pushover" and r.get("delivered") == 1
                 and "bucket_outcome" not in r]  # the per-channel page row
    assert len(page_rows) == 1


@pytest.mark.asyncio
async def test_intruder_still_repeats(monkeypatch):
    rig = _Rig(monkeypatch, "away")
    await rig.arm("intruder")
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.delays[-1] == 30
    await rig.tick()
    await rig.tick()
    assert rig.resends() == 2
    assert rig.rows(SKIP) == []


@pytest.mark.asyncio
async def test_life_safety_slot_not_displaced(monkeypatch):
    """An exterior_person CRITICAL arriving while an intruder slot is active
    neither takes nor caps the intruder chain."""
    rig = _Rig(monkeypatch, "away")
    await rig.arm("intruder")
    episode = rig.nm._active_alert_data["episode_id"]
    await rig.nm.async_notify(
        "perimeter_alert", Severity.CRITICAL, "Perimeter Alert",
        "Person on porch", hazard_type="exterior_person", location="back_yard",
    )
    assert rig.nm._active_alert_data["hazard_type"] == "intruder"
    assert rig.nm._active_alert_data["episode_id"] == episode
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.rows(SKIP) == []
    rig.nm._send_pushover.reset_mock()
    await rig.tick()
    assert rig.resends() == 1


@pytest.mark.asyncio
async def test_does_not_mark_home_budget(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await rig.arm("exterior_person")
    assert len(rig.rows(SKIP)) == 1
    assert rig.nm._repeat_home_budget == {}


@pytest.mark.asyncio
async def test_restored_exterior_slot_capped_on_tick(monkeypatch):
    """A pre-ship REPEATING exterior_person slot restored after restart sends
    nothing on its next tick and is capped (away: the home cap would not)."""
    row = {
        "id": 7,
        "coordinator_id": "perimeter_alert", "title": "Perimeter Alert",
        "message": "Person on porch", "hazard_type": "exterior_person",
        "location": "front_yard", "timestamp": T0.isoformat(),
    }
    rig = _Rig(monkeypatch, "away", db=_FakeDB(active_row=row))
    rig.now[0] = T0 + timedelta(seconds=600)
    await rig.nm._recover_state_from_db()
    assert rig.nm.alert_state == AlertState.REPEATING
    await rig.tick()
    assert rig.resends() == 0
    assert rig.nm.alert_state == AlertState.COOLDOWN
    assert len(rig.rows(SKIP)) == 1
    assert rig.rows("repeat") == []


@pytest.mark.asyncio
async def test_kill_switch_restores_repeats(monkeypatch):
    """PERIMETER_VISIT_GAP_S = 0 -> pre-cycle ladder (D3 skipped too)."""
    monkeypatch.setattr(nm_mod, "PERIMETER_VISIT_GAP_S", 0)
    rig = _Rig(monkeypatch, "away")
    await rig.arm("exterior_person")
    assert rig.nm.alert_state == AlertState.REPEATING
    await rig.tick()
    assert rig.resends() == 1
    assert rig.rows(SKIP) == []


def _digest_rows(rig):
    return [r for r in rig.db.rows if r.get("channel") == "digest"]


@pytest.mark.asyncio
async def test_enter_alerting_skip_writes_no_digest(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await rig.arm("exterior_person")
    assert len(rig.rows(SKIP)) == 1
    assert _digest_rows(rig) == []


@pytest.mark.asyncio
async def test_restored_slot_skip_writes_no_digest(monkeypatch):
    row = {
        "id": 7,
        "coordinator_id": "perimeter_alert", "title": "Perimeter Alert",
        "message": "Person on porch", "hazard_type": "exterior_person",
        "location": "front_yard", "timestamp": T0.isoformat(),
    }
    rig = _Rig(monkeypatch, "away", db=_FakeDB(active_row=row))
    rig.now[0] = T0 + timedelta(seconds=600)
    await rig.nm._recover_state_from_db()
    await rig.tick()
    assert len(rig.rows(SKIP)) == 1
    assert _digest_rows(rig) == []


@pytest.fixture(autouse=True)
def _nm_gentle_pinned_off(monkeypatch):
    """NM-REPEAT-SCHEDULE-GENTLE-1: these tests pin the pre-cycle repeat
    cadence (one paging round on every channel per _repeat_alert call); they
    run under the kill switch. Gentle schedule: test_nm_gentle_*."""
    from _nm_gentle_pin import pin_gentle_off
    pin_gentle_off(monkeypatch, globals().get("nm_mod"), globals().get("_nm_mod"))
