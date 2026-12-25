"""NM alerts cycle 1 D1: the life-safety floor is real (INV-LS, INV-LS-OWNER).

Each load-bearing site has a named test that goes RED when it is neutered:
bucket exemption (3 sites), silence exemption, floor fallback, owner fallback.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from conftest_db import real_schema_db  # noqa: F401
from test_nm_no_channel_fired import _naive_nm_clock  # noqa: F401
from nm_cycle1_harness import (
    OJI, OWNER_UID, Severity, audit, build, live_cfg, nm_mod, notify, person,
    rows,
)
from custom_components.universal_room_automation.const import (
    CONF_NM_PERSONS, CONF_NM_TTS_ENABLED,
)

OWNER = (OWNER_UID, OJI, "notify.mobile_app_oji_phone")


def _drain(nm, ch):
    nm._bucket_refill()
    nm._bucket_tokens[ch] = 0.0
    nm._bucket_refill = lambda *a, **k: None


@pytest.mark.asyncio
async def test_bucket_exempts_ls_high(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    _drain(nm, "companion")
    before = nm._overflow_dropped_total
    await notify(nm, "water_leak", Severity.HIGH, "leak")
    assert sends.channels() == ["companion"]
    assert nm._overflow_dropped_total == before


@pytest.mark.asyncio
async def test_bucket_still_limits_non_ls_high(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    _drain(nm, "companion")
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert sends.channels() == []


def test_channel_ready_exempts_ls_high():
    """`_channel_ready` (TTS / lights / repeat single-shot gate)."""
    nm, _db, _s = build(None, live_cfg([person()]))
    _drain(nm, "companion")
    assert nm._channel_ready("companion", Severity.HIGH, "smoke") is True
    assert nm._channel_ready("companion", Severity.HIGH, "lock_unverified") is False


@pytest.mark.asyncio
async def test_dry_run_bucket_exempts_ls_high(real_schema_db, caplog):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    nm._dry_run_active = True
    _drain(nm, "companion")
    caplog.set_level("DEBUG")
    nm._gate_channels_for_notify([person()], Severity.HIGH, "water_leak", "t")
    assert "bucket would block" not in caplog.text
    nm._gate_channels_for_notify([person()], Severity.HIGH, "lock_unverified", "t")
    assert "bucket would block" in caplog.text


def _silence(nm):
    nm._silence_until = nm_mod.dt_util.utcnow() + timedelta(minutes=30)


@pytest.mark.asyncio
async def test_silence_exempts_ls_high(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    _silence(nm)
    await notify(nm, "freeze_risk", Severity.HIGH, "freeze")
    assert sends.channels() == ["companion"]


@pytest.mark.asyncio
async def test_silence_still_holds_non_ls_high(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    _silence(nm)
    assert await notify(nm, "lock_unverified", Severity.HIGH, "lock") is False
    assert sends.channels() == []


@pytest.mark.asyncio
async def test_floor_fallback_ls_high_when_floor_empty(real_schema_db):
    """Companion floor CRITICAL, HIGH leak: legacy router set is empty."""
    nm, db, sends = build(real_schema_db, live_cfg([person()], companion_sev="CRITICAL"))
    await notify(nm, "water_leak", Severity.HIGH, "leak")
    assert sends.channels() == ["companion"]
    a = audit(real_schema_db)
    assert [x["route_reason"] for x in a] == ["ls_floor_fallback"]
    assert [x["bucket_outcome"] for x in a] == ["accepted"]


@pytest.mark.asyncio
async def test_floor_fallback_real_gate_floor_critical(real_schema_db):
    """Same through the real `_gate_channels_for_notify` (no stub) with the
    bucket also drained: the fallback sends outside the gate."""
    nm, db, sends = build(real_schema_db, live_cfg([person()], companion_sev="CRITICAL"))
    _drain(nm, "companion")
    await notify(nm, "smoke", Severity.HIGH, "smoke")
    assert sends.channels() == ["companion"]


@pytest.mark.asyncio
async def test_floor_fallback_not_for_explicit_override(real_schema_db):
    p = person(overrides={"water_leak": {"HIGH": {"companion": False}}})
    nm, db, sends = build(real_schema_db, live_cfg([p], companion_sev="CRITICAL"),
                          owner=None)
    await notify(nm, "water_leak", Severity.HIGH, "leak")
    # the stored override is authoritative: no per-person send
    assert [c for c in sends.channels() if c != "companion"] == []
    assert "ls_floor_fallback" not in [x["route_reason"] for x in audit(real_schema_db)]


@pytest.mark.asyncio
async def test_floor_fallback_owner_not_double_sent(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()], companion_sev="CRITICAL"),
                          owner=OWNER)
    await notify(nm, "smoke", Severity.HIGH, "smoke")
    # one send: the floor fallback counts as fired, so the owner fallback
    # does not send again
    assert sends.channels() == ["companion"]
    assert "ls_owner_fallback" not in [x["route_reason"] for x in audit(real_schema_db)]


@pytest.mark.asyncio
async def test_extra_ls_hazard_covered(real_schema_db, monkeypatch):
    monkeypatch.setattr(
        nm_mod, "is_life_safety_hazard",
        lambda hass, hz: hz in ("smoke", "radon"),
    )
    nm, db, sends = build(real_schema_db, live_cfg([person()], companion_sev="CRITICAL"))
    await notify(nm, "radon", Severity.HIGH, "radon")
    assert sends.channels() == ["companion"]


# ---------------------------------------------------------------- owner (D1.4)

def _empty_cfg(**kw):
    cfg = live_cfg([], **kw)
    cfg[CONF_NM_PERSONS] = []
    return cfg


@pytest.mark.asyncio
async def test_owner_fallback_empty_saved_list_ls_only(real_schema_db, monkeypatch):
    issues = []
    monkeypatch.setattr(nm_mod.NotificationManager, "_raise_ls_owner_issue",
                        lambda self, d: issues.append(d) or setattr(self, "_ls_owner_issue_active", True))
    nm, db, sends = build(real_schema_db, _empty_cfg(), owner=OWNER)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert [(c[0], c[1][3]) for c in sends.calls] == [
        ("companion", "notify.mobile_app_oji_phone")]
    assert issues
    sends.calls.clear()
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert sends.calls == []
    assert rows(real_schema_db, "title='lock'") == []


@pytest.mark.asyncio
async def test_owner_fallback_with_tts_enabled(real_schema_db):
    nm, db, sends = build(real_schema_db, _empty_cfg(**{CONF_NM_TTS_ENABLED: True}),
                          owner=OWNER)
    nm._config["nm_tts_severity"] = "LOW"
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert "tts" in sends.channels()
    assert "companion" in sends.channels()


@pytest.mark.asyncio
async def test_owner_fallback_lazy_before_derive(real_schema_db):
    """Derivation never ran (`_derived` None): owner resolved on demand."""
    nm, db, sends = build(real_schema_db, _empty_cfg(), owner=OWNER)
    assert nm._derived is None
    await notify(nm, "water_leak", Severity.HIGH, "leak")
    assert sends.channels() == ["companion"]
    a = audit(real_schema_db)
    assert a[-1]["route_reason"] == "ls_owner_fallback"


@pytest.mark.asyncio
async def test_owner_without_person_no_send_issue_raised(real_schema_db, monkeypatch):
    issues = []
    monkeypatch.setattr(nm_mod.NotificationManager, "_raise_ls_owner_issue",
                        lambda self, d: issues.append(d))
    nm, db, sends = build(real_schema_db, _empty_cfg(), owner=(OWNER_UID, None, None))
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert sends.calls == []
    assert issues == ["the owner has no person entry"]


@pytest.mark.asyncio
async def test_owner_fallback_repairs_issue(real_schema_db, monkeypatch):
    created, deleted = [], []
    from homeassistant.helpers import issue_registry as ir
    monkeypatch.setattr(ir, "async_create_issue", lambda *a, **k: created.append(a[2]))
    monkeypatch.setattr(ir, "async_delete_issue", lambda *a, **k: deleted.append(a[2]))
    nm, db, sends = build(real_schema_db, _empty_cfg(), owner=OWNER)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert created == ["nm_no_life_safety_recipient"]
    assert deleted == []


@pytest.mark.asyncio
async def test_repairs_issue_cleared_on_route(real_schema_db, monkeypatch):
    deleted = []
    from homeassistant.helpers import issue_registry as ir
    monkeypatch.setattr(ir, "async_create_issue", lambda *a, **k: None)
    monkeypatch.setattr(ir, "async_delete_issue", lambda *a, **k: deleted.append(a[2]))
    nm, db, sends = build(real_schema_db, _empty_cfg(), owner=OWNER)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke1", location="A")
    # options save adds a recipient with a life-safety route
    nm._config[CONF_NM_PERSONS] = [person()]
    nm._on_options_refreshed()
    assert deleted == ["nm_no_life_safety_recipient"]


@pytest.mark.asyncio
async def test_repairs_issue_cleared_on_next_normal_ls_route(real_schema_db, monkeypatch):
    deleted = []
    from homeassistant.helpers import issue_registry as ir
    monkeypatch.setattr(ir, "async_create_issue", lambda *a, **k: None)
    monkeypatch.setattr(ir, "async_delete_issue", lambda *a, **k: deleted.append(a[2]))
    nm, db, sends = build(real_schema_db, _empty_cfg(), owner=OWNER)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke1", location="A")
    nm._config[CONF_NM_PERSONS] = [person()]
    await notify(nm, "water_leak", Severity.HIGH, "leak", location="B")
    assert deleted == ["nm_no_life_safety_recipient"]


@pytest.mark.asyncio
async def test_owner_fallback_repeats_and_can_ack(real_schema_db, monkeypatch):
    nm, db, sends = build(real_schema_db, _empty_cfg(), owner=OWNER)
    monkeypatch.setattr(nm_mod, "async_call_later", lambda *a, **k: (lambda: None))
    monkeypatch.setattr(nm_mod, "async_dispatcher_send", lambda *a, **k: None)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert OJI in nm._ls_owner_fallback_ids
    sends.calls.clear()
    await nm._repeat_alert()
    assert [c[1][3] for c in sends.for_channel("companion")] == [
        "notify.mobile_app_oji_phone"]
    # the owner's companion Acknowledge is admitted by the ack allowlist
    event = type("E", (), {"context": type("C", (), {"user_id": OWNER_UID})()})()
    assert nm._person_for_companion_event(event) == OJI


@pytest.mark.asyncio
async def test_owner_fallback_episode_cleared_on_ack(real_schema_db, monkeypatch):
    nm, db, sends = build(real_schema_db, _empty_cfg(), owner=OWNER)
    monkeypatch.setattr(nm_mod, "async_call_later", lambda *a, **k: (lambda: None))
    monkeypatch.setattr(nm_mod, "async_dispatcher_send", lambda *a, **k: None)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert OJI in nm._ls_owner_fallback_ids
    await nm.async_acknowledge(acked_by_person=OJI, acked_by_channel="companion")
    assert nm._ls_owner_fallback_ids == set()


@pytest.mark.asyncio
async def test_floor_fallback_not_when_routed_channel_fired(real_schema_db):
    """Companion floor HIGH fires normally: no extra fallback send."""
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    await notify(nm, "water_leak", Severity.HIGH, "leak")
    assert sends.channels() == ["companion"]


@pytest.mark.asyncio
async def test_floor_fallback_skips_failed_channel(real_schema_db):
    """Companion attempted and failed: the fallback takes the next channel
    with a handle (WhatsApp), never the one that just failed."""
    nm, db, sends = build(real_schema_db, live_cfg([person()]),
                          ok={"companion": False})
    await notify(nm, "water_leak", Severity.HIGH, "leak")
    assert sends.channels() == ["companion", "whatsapp"]


@pytest.fixture(autouse=True)
def _nm_gentle_pinned_off(monkeypatch):
    """NM-REPEAT-SCHEDULE-GENTLE-1: these tests pin the pre-cycle repeat
    cadence (one paging round on every channel per _repeat_alert call); they
    run under the kill switch. Gentle schedule: test_nm_gentle_*."""
    from _nm_gentle_pin import pin_gentle_off
    pin_gentle_off(monkeypatch, globals().get("nm_mod"), globals().get("_nm_mod"))
