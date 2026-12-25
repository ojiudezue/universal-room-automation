"""NM alerts cycle 1 D3: only life safety repeats (INV-REPEAT-LS-ONLY)."""
from __future__ import annotations

import pytest

from conftest_db import real_schema_db  # noqa: F401
from test_nm_no_channel_fired import _naive_nm_clock  # noqa: F401
from nm_cycle1_harness import (
    Severity, build, live_cfg, nm_mod, notify, person, rows,
)
from custom_components.universal_room_automation.domain_coordinators.notification_manager import (  # noqa: E501
    AlertState,
)


@pytest.fixture
def no_timers(monkeypatch):
    later = []
    monkeypatch.setattr(nm_mod, "async_call_later",
                        lambda h, d, cb: later.append(d) or (lambda: None))
    monkeypatch.setattr(nm_mod, "async_dispatcher_send", lambda *a, **k: None)
    return later


@pytest.mark.asyncio
async def test_non_ls_critical_no_slot_no_repeat(real_schema_db, no_timers):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    await notify(nm, "generator", Severity.CRITICAL, "gen")
    assert sends.channels() == ["companion", "whatsapp"]
    assert nm._alert_state == AlertState.IDLE
    assert nm._active_alert_data is None
    real = rows(real_schema_db, "message!='[audit]' AND severity='CRITICAL'")
    assert real and all(r["acknowledged"] == 1 for r in real)
    for _ in range(3):
        await nm._repeat_alert()
    assert len(sends.calls) == 2


@pytest.mark.asyncio
async def test_ls_critical_repeats_unchanged(real_schema_db, no_timers):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert nm._alert_state in (AlertState.ALERTING, AlertState.REPEATING)
    n = len(sends.calls)
    await nm._repeat_alert()
    assert len(sends.calls) > n


@pytest.mark.asyncio
async def test_extra_ls_hazard_repeats(real_schema_db, no_timers, monkeypatch):
    monkeypatch.setattr(nm_mod, "is_life_safety_hazard",
                        lambda hass, h: h in ("smoke", "radon"))
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    await notify(nm, "radon", Severity.CRITICAL, "radon")
    assert nm._active_alert_data["hazard_type"] == "radon"


@pytest.mark.asyncio
async def test_kill_switch_restores_repeat(real_schema_db, no_timers, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_REPEAT_LIFE_SAFETY_ONLY", False)
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    await notify(nm, "generator", Severity.CRITICAL, "gen")
    assert nm._active_alert_data["hazard_type"] == "generator"


@pytest.mark.asyncio
async def test_non_ls_while_ls_slot_active_leaves_slot(real_schema_db, no_timers):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    await notify(nm, "generator", Severity.CRITICAL, "gen")
    assert nm._active_alert_data["hazard_type"] == "smoke"


@pytest.mark.asyncio
async def test_restore_drops_non_ls_slot(real_schema_db, no_timers):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    await db.log_notification("energy", "CRITICAL", "Envoy write not applied",
                              "m", "envoy_write_verification", "battery",
                              "person.oji", "companion", 1)
    await nm._recover_state_from_db()
    assert nm._alert_state != AlertState.REPEATING
    assert nm._active_alert_data is None
    r = rows(real_schema_db, "hazard_type='envoy_write_verification'")
    assert r[0]["acknowledged"] == 1


@pytest.mark.asyncio
async def test_restore_keeps_ls_slot(real_schema_db, no_timers):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    await db.log_notification("safety", "CRITICAL", "Smoke", "m", "smoke",
                              "Kitchen", "person.oji", "companion", 1)
    await nm._recover_state_from_db()
    assert nm._alert_state == AlertState.REPEATING


@pytest.fixture(autouse=True)
def _nm_gentle_pinned_off(monkeypatch):
    """NM-REPEAT-SCHEDULE-GENTLE-1: these tests pin the pre-cycle repeat
    cadence (one paging round on every channel per _repeat_alert call); they
    run under the kill switch. Gentle schedule: test_nm_gentle_*."""
    from _nm_gentle_pin import pin_gentle_off
    pin_gentle_off(monkeypatch, globals().get("nm_mod"), globals().get("_nm_mod"))
