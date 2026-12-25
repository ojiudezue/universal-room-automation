"""NM alerts cycle 1 D2: no void for non-life-safety alerts (INV-NO-VOID,
INV-ONE-PER-EVENT, INV-LS-ONLY-RESIDENT)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from conftest_db import real_schema_db  # noqa: F401
from test_nm_no_channel_fired import _naive_nm_clock  # noqa: F401
from nm_cycle1_harness import (
    NM_DELIVERY_DIGEST, NM_DELIVERY_IMMEDIATE, OJI, SHIRLEY, Severity, audit,
    build, held, live_cfg, nm_mod, notify, person, rows,
    MADRONE_EXTERIOR_OVERRIDE,
)
from custom_components.universal_room_automation.const import (
    CONF_NM_PERSON_DELIVERY_PREF, CONF_NM_PERSON_DND_BYPASS_SEVERITIES,
    CONF_NM_PERSON_ROUTING_MATRIX, NM_DELIVERY_OFF,
)
from custom_components.universal_room_automation.database import NM_HELD_CHANNEL


def test_held_channel_matches_nm_fallback_channel():
    assert NM_HELD_CHANNEL == nm_mod.NM_DIGEST_FALLBACK_CHANNEL == "digest"


# ---------------------------------------------------------------- V2 / V1

@pytest.mark.asyncio
async def test_v2_digest_pref_coerced_high_held(real_schema_db):
    """Primary (Wigton live shape): Sleep/quiet, digest-pref person, HIGH
    exterior_vehicle with image -> no send, one held row, one held audit."""
    nm, db, sends = build(real_schema_db, live_cfg([person(pref=NM_DELIVERY_DIGEST)]),
                          house_state="sleep", quiet=True)
    await notify(nm, "exterior_vehicle", Severity.HIGH, "car",
                 snapshot_url="http://x/y.jpg")
    assert sends.calls == []
    assert [r["severity"] for r in held(real_schema_db, OJI)] == ["HIGH"]
    assert [a["bucket_outcome"] for a in audit(real_schema_db)] == ["held_for_summary"]


@pytest.mark.asyncio
async def test_v2_immediate_pref_held(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]), quiet=True)
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert sends.calls == []
    assert len(held(real_schema_db, OJI)) == 1


@pytest.mark.asyncio
async def test_pref_off_same_rule_v1_v2(real_schema_db):
    """Stored off: never held at V1 (MEDIUM) nor at V2 (HIGH coerced);
    V2 labels its audit row pref_off."""
    p = person()
    p[CONF_NM_PERSON_DELIVERY_PREF] = NM_DELIVERY_OFF
    nm, db, sends = build(real_schema_db, live_cfg([p]), quiet=True)
    # V1 (nobody bypasses): the helper refuses the stored-off recipient.
    assert await notify(nm, "circuit_anomaly", Severity.MEDIUM, "m1") is False
    assert await notify(nm, "lock_unverified", Severity.HIGH, "h0") is False
    assert rows(real_schema_db) == []
    # V2: a second recipient bypasses DND at HIGH, so the loop runs; the
    # stored-off recipient is refused by the same helper rule -> pref_off.
    other = person(SHIRLEY)
    other[CONF_NM_PERSON_DND_BYPASS_SEVERITIES] = ["HIGH", "CRITICAL"]
    nm._config["nm_persons"] = [p, other]
    await notify(nm, "lock_unverified", Severity.HIGH, "h1")
    assert held(real_schema_db) == []
    oji_audit = [a for a in audit(real_schema_db) if a["person_id"] == OJI]
    assert [a["route_reason"] for a in oji_audit] == ["pref_off"]


@pytest.mark.asyncio
async def test_v1_moved_after_dedup_no_dup_rows(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]), quiet=True)
    assert await notify(nm, "circuit_anomaly", Severity.MEDIUM, "m") is True
    assert await notify(nm, "circuit_anomaly", Severity.MEDIUM, "m") is False
    assert len(held(real_schema_db)) == 1
    assert nm._quiet_suppressions == 1


@pytest.mark.asyncio
async def test_v1_kill_switch_original_position(real_schema_db, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_HOLD_FOR_SUMMARY_ENABLED", False)
    nm, db, sends = build(real_schema_db, live_cfg([person()]), quiet=True)
    assert await notify(nm, "circuit_anomaly", Severity.MEDIUM, "m") is False
    assert rows(real_schema_db) == []
    assert nm._quiet_suppressions == 1


@pytest.mark.asyncio
async def test_v1_hold_returns_true_stuck_signal_latches(real_schema_db, monkeypatch):
    """Two stuck-signal ticks across the dedup window: exactly one held row
    (the first returns True so fire_stuck_signal latches)."""
    from custom_components.universal_room_automation.domain_coordinators import (
        _stuck_signal_nm as ss,
    )
    ss.reset_latches_for_tests()
    nm, db, sends = build(real_schema_db, live_cfg([person()]), quiet=True)
    nm.hass.data["universal_room_automation"]["notification_manager"] = nm
    monkeypatch.setattr(ss, "_kill_switch_on", lambda hass: True)
    monkeypatch.setattr(ss, "_write_stuck_anomaly", lambda *a, **k: _noop())
    assert await ss.fire_stuck_signal(nm.hass, "chatter", ("x",), "d") is True
    nm._dedup_cache.clear()
    assert await ss.fire_stuck_signal(nm.hass, "chatter", ("x",), "d") is False
    assert len(held(real_schema_db)) == 1
    ss.reset_latches_for_tests()


async def _noop():
    return None


# ---------------------------------------------------------------- V3

@pytest.mark.asyncio
async def test_v3a_override_branch_bucket_closed_held(real_schema_db):
    """Madrone override (companion+WhatsApp), companion bucket empty and the
    WhatsApp send fails -> one held row (V3a, non-legacy branch)."""
    p = person(overrides=MADRONE_EXTERIOR_OVERRIDE)
    nm, db, sends = build(real_schema_db, live_cfg([p], whatsapp_sev="LOW"),
                          ok={"whatsapp": False})
    nm._bucket_refill()
    nm._bucket_tokens["companion"] = 0.0
    nm._bucket_refill = lambda *a, **k: None
    await notify(nm, "exterior_person", Severity.HIGH, "porch")
    assert len(held(real_schema_db, OJI)) == 1
    assert rows(real_schema_db, "channel='whatsapp'")[0]["delivered"] == -1


@pytest.mark.asyncio
async def test_v3b_legacy_floor_empty_held(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    await notify(nm, "circuit_anomaly", Severity.MEDIUM, "m")
    assert sends.calls == []
    assert len(held(real_schema_db, OJI)) == 1


@pytest.mark.asyncio
async def test_explicit_override_empty_not_held(real_schema_db):
    p = person(overrides={"circuit_anomaly": {"MEDIUM": {"companion": False}}})
    nm, db, sends = build(real_schema_db, live_cfg([p]))
    await notify(nm, "circuit_anomaly", Severity.MEDIUM, "m")
    assert held(real_schema_db) == []
    assert [a["bucket_outcome"] for a in audit(real_schema_db)] == ["no_channel_fired"]


@pytest.mark.asyncio
async def test_explicit_matrix_empty_not_held(real_schema_db):
    p = person()
    p[CONF_NM_PERSON_ROUTING_MATRIX] = {"MEDIUM": {"companion": False}}
    nm, db, sends = build(real_schema_db, live_cfg([p]))
    await notify(nm, "circuit_anomaly", Severity.MEDIUM, "m")
    assert held(real_schema_db) == []


@pytest.mark.asyncio
async def test_class_filter_not_held(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person(), person(SHIRLEY)]))
    nm._derived_persons = []
    type(nm)._ls_only_ids  # property exists
    nm._config["nm_persons"][1]["_life_safety_only"] = True
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert rows(real_schema_db, "person_id=?", (SHIRLEY,)) == []


@pytest.mark.asyncio
async def test_ls_only_resident_quiet_hours_no_raise_owner_still_sent(real_schema_db):
    """A life-safety-only resident FIRST in the list during quiet hours:
    no row for them, the owner after them is still processed."""
    res = person(SHIRLEY)
    res["_life_safety_only"] = True
    nm, db, sends = build(real_schema_db, live_cfg([res, person()]), quiet=True)
    assert await notify(nm, "lock_unverified", Severity.HIGH, "lock") is True
    assert rows(real_schema_db, "person_id=?", (SHIRLEY,)) == []
    assert len(held(real_schema_db, OJI)) == 1
    sends.calls.clear()
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert len(sends.for_channel("companion")) == 2


# ---------------------------------------------------------------- V6

@pytest.mark.asyncio
async def test_v6_companion_failure_not_fired(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person(whatsapp=False)]),
                          ok={"companion": False})
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert rows(real_schema_db, "channel='companion'")[0]["delivered"] == -1
    assert "accepted" not in [a["bucket_outcome"] for a in audit(real_schema_db)]
    assert len(held(real_schema_db, OJI)) == 1


@pytest.mark.asyncio
async def test_failed_send_not_in_channels_fired(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person(whatsapp=False)]),
                          ok={"companion": False})
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert nm._last_notification["channels"] == []


@pytest.mark.asyncio
async def test_v6_pushover_imessage_return_bool(monkeypatch):
    from test_notification_manager import _make_hass, _make_config
    hass = _make_hass()
    nm = nm_mod.NotificationManager(hass, _make_config())
    assert await nm._send_pushover("t", "m", Severity.LOW, "k") is True
    assert await nm._send_imessage("t", "m", "a@b") is True
    assert await nm._send_companion("t", "m", Severity.LOW, "notify.x") is True
    hass.services.async_call.side_effect = RuntimeError("down")
    assert await nm._send_pushover("t", "m", Severity.LOW, "k") is False
    assert await nm._send_imessage("t", "m", "a@b") is False
    assert await nm._send_companion("t", "m", Severity.LOW, "notify.x") is False
    nm._dry_run_active = True
    nm._log_dry_run = lambda **k: _noop()
    assert await nm._send_pushover("t", "m", Severity.LOW, "k") is True
    assert await nm._send_companion("t", "m", Severity.LOW, "notify.x") is True
    assert await nm._send_imessage("t", "m", "a@b") is True


# ---------------------------------------------------------------- LS never held

@pytest.mark.asyncio
@pytest.mark.parametrize("hz", ["smoke", "carbon_monoxide", "water_leak", "extra"])
async def test_ls_never_held(real_schema_db, monkeypatch, hz):
    if hz == "extra":
        monkeypatch.setattr(nm_mod, "is_life_safety_hazard",
                            lambda hass, h: h == "extra")
    nm, db, sends = build(real_schema_db, live_cfg([person()]), quiet=True)
    await notify(nm, hz, Severity.CRITICAL, hz)
    assert sends.for_channel("companion")
    assert held(real_schema_db) == []
    assert nm._alert_state.value != "idle"


@pytest.mark.asyncio
async def test_ls_never_held_even_when_send_fails(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person(whatsapp=False)]),
                          ok={"companion": False})
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert held(real_schema_db) == []


@pytest.mark.asyncio
async def test_repeat_round_no_held_row(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    assert await nm._queue_summary_row(
        person(), "c", Severity.MEDIUM, "t", "m", "x", "L", set(),
        repeat_round=True,
    ) is False
    assert rows(real_schema_db) == []


@pytest.mark.asyncio
async def test_existing_fallback_routes_through_helper_dry_run(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person(pref=NM_DELIVERY_DIGEST)]))
    nm._dry_run_active = True
    await notify(nm, "circuit_anomaly", Severity.MEDIUM, "m")
    h = held(real_schema_db)
    assert len(h) == 1 and h[0]["dry_run"] == 1


@pytest.mark.asyncio
async def test_dry_run_held_rows_excluded(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]), quiet=True)
    nm._dry_run_active = True
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert held(real_schema_db)[0]["dry_run"] == 1
    assert await db.get_pending_digest(OJI, include_held=True) == []


# ---------------------------------------------------------------- V4 reader

def _ins(conn, sev, channel, msg="m", delivered=0, dry=0, ts=None, pid=OJI):
    conn.execute(
        "INSERT INTO notification_log (timestamp, coordinator_id, severity, "
        "title, message, person_id, channel, delivered, dry_run) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (ts or datetime.utcnow().isoformat(), "c", sev, f"{sev}-{channel}",
         msg, pid, channel, delivered, dry),
    )


@pytest.mark.asyncio
async def test_pending_digest_reads_high_fallback_only(real_schema_db):
    nm, db, _ = build(real_schema_db, live_cfg([person()]))
    _ins(real_schema_db, "HIGH", "digest")
    _ins(real_schema_db, "HIGH", None, msg="[audit]")
    _ins(real_schema_db, "HIGH", "companion,whatsapp", msg="[audit]")
    _ins(real_schema_db, "HIGH", "companion")
    got = await db.get_pending_digest(OJI, include_held=True)
    assert [r["title"] for r in got] == ["HIGH-digest"]
    assert await db.get_pending_digest(OJI) == []


@pytest.mark.asyncio
async def test_mark_widened_by_channel_not_severity(real_schema_db):
    nm, db, _ = build(real_schema_db, live_cfg([person()]))
    _ins(real_schema_db, "HIGH", "digest")
    _ins(real_schema_db, "HIGH", "companion")
    _ins(real_schema_db, "MEDIUM", "whatsapp")
    await db.mark_digest_delivered(OJI, 10**6, include_held=True)
    d = {r["title"]: r["delivered"] for r in rows(real_schema_db)}
    assert d == {"HIGH-digest": 2, "HIGH-companion": 0, "MEDIUM-whatsapp": 2}


# ---------------------------------------------------------------- V5 summary

@pytest.mark.asyncio
async def test_immediate_timer_silent_when_nothing_held(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    await nm._fire_digest(OJI, person())
    assert sends.calls == []


@pytest.mark.asyncio
async def test_immediate_summary_held_rows_only_no_sections(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    nm._build_optimizer_digest_section = lambda: "OPTIMIZER"
    nm._build_music_following_digest_section = lambda: "MUSIC"
    nm._build_room_rules_digest_section = lambda: "RULES"
    _ins(real_schema_db, "HIGH", "digest")
    await nm._fire_digest(OJI, person())
    body = sends.calls[0][1][1]
    assert "HIGH-digest" in body
    for s in ("OPTIMIZER", "MUSIC", "RULES", "All quiet"):
        assert s not in body
    assert held(real_schema_db)[0]["delivered"] == 2


@pytest.mark.asyncio
async def test_backlog_lookback_drains_silently(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    old = (datetime.utcnow() - timedelta(hours=31)).isoformat()
    new = (datetime.utcnow() - timedelta(hours=29)).isoformat()
    _ins(real_schema_db, "MEDIUM", "digest", ts=old)
    real_schema_db.execute("UPDATE notification_log SET title='OLD'")
    _ins(real_schema_db, "MEDIUM", "digest", ts=new)
    await nm._fire_digest(OJI, person())
    body = sends.calls[0][1][1]
    assert "OLD" not in body and "MEDIUM-digest" in body
    assert all(r["delivered"] == 2 for r in held(real_schema_db))


@pytest.mark.asyncio
async def test_old_backlog_drained_once_no_tripwire_loop(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    old = (datetime.utcnow() - timedelta(hours=40)).isoformat()
    _ins(real_schema_db, "MEDIUM", "digest", ts=old)
    await nm._fire_digest(OJI, person())
    assert sends.calls == []
    assert held(real_schema_db)[0]["delivered"] == 2
    assert await db.count_held_unsummarised_before(
        "digest", datetime.utcnow().isoformat()) == 0


@pytest.mark.asyncio
async def test_deliver_digest_failure_marks_nothing(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]), ok=False)
    _ins(real_schema_db, "HIGH", "digest")
    await nm._fire_digest(OJI, person())
    assert held(real_schema_db)[0]["delivered"] == 0
    assert OJI not in nm._last_digest_flush


@pytest.mark.asyncio
async def test_timers_every_recipient_except_ls_only(real_schema_db, monkeypatch):
    calls = []
    monkeypatch.setattr(nm_mod, "async_track_time_change",
                        lambda hass, cb, **k: calls.append(cb.args[0]) or (lambda: None))
    res = person(SHIRLEY)
    res["_life_safety_only"] = True
    nm, db, sends = build(real_schema_db, live_cfg([person(), res]))
    nm._digest_unsubs.clear()
    nm._setup_digest_timers()
    assert calls == [OJI]


@pytest.mark.asyncio
async def test_held_tripwire(real_schema_db, monkeypatch):
    fired = []

    async def _fire(hass, kind, key, diag, **k):
        fired.append(kind)
        return True

    from custom_components.universal_room_automation.domain_coordinators import (
        _stuck_signal_nm as ss,
    )
    monkeypatch.setattr(ss, "fire_stuck_signal", _fire)
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    _ins(real_schema_db, "HIGH", "digest",
         ts=(datetime.utcnow() - timedelta(hours=31)).isoformat())
    await nm._check_held_tripwire(force=True)
    assert fired == ["nm_held_not_summarised"]
    fired.clear()
    real_schema_db.execute("UPDATE notification_log SET delivered=2")
    await nm._check_held_tripwire(force=True)
    assert fired == []


@pytest.mark.asyncio
async def test_v2_held_when_other_recipient_bypasses(real_schema_db):
    """V2 proper: one recipient bypasses DND (so V1 does not fire), the
    other is in quiet hours with immediate pref -> held at V2."""
    other = person(SHIRLEY)
    other[CONF_NM_PERSON_DND_BYPASS_SEVERITIES] = ["HIGH", "CRITICAL"]
    nm, db, sends = build(real_schema_db, live_cfg([person(), other]), quiet=True)
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert len(held(real_schema_db, OJI)) == 1
    assert held(real_schema_db, SHIRLEY) == []


@pytest.mark.asyncio
async def test_deliver_digest_companion_failure_marks_nothing(real_schema_db):
    from custom_components.universal_room_automation.const import (
        CONF_NM_PERSON_DIGEST_CHANNELS,
    )
    p = person(whatsapp=False)
    p[CONF_NM_PERSON_DIGEST_CHANNELS] = ["companion"]
    nm, db, sends = build(real_schema_db, live_cfg([p]), ok={"companion": False})
    _ins(real_schema_db, "HIGH", "digest")
    await nm._fire_digest(OJI, p)
    assert sends.channels() == ["companion"]
    assert held(real_schema_db)[0]["delivered"] == 0


@pytest.fixture(autouse=True)
def _nm_gentle_pinned_off(monkeypatch):
    """NM-REPEAT-SCHEDULE-GENTLE-1: these tests pin the pre-cycle repeat
    cadence (one paging round on every channel per _repeat_alert call); they
    run under the kill switch. Gentle schedule: test_nm_gentle_*."""
    from _nm_gentle_pin import pin_gentle_off
    pin_gentle_off(monkeypatch, globals().get("nm_mod"), globals().get("_nm_mod"))
