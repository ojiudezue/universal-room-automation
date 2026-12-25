"""NM-MULTI-ALERT-TRACKING-1 (SIMPLIFY): life-safety keeps NM's single slot.

Drives the REAL Safety -> CoordinatorManager -> NotificationManager path for
the smoke alert and the REAL ``async_notify`` -> ``_enter_alerting`` path for
the perimeter CRITICAL. Oracles are literals: urgent smoke cadence 30 s, the
perimeter hazard token "exterior_person", ack target (safety, smoke).
"""
from __future__ import annotations

import asyncio

import sqlite3
from unittest.mock import AsyncMock

import pytest

from test_safety_nm_refire import (  # noqa: F401  (clock is a fixture)
    AlertState,
    Rig,
    clock,
    nm_mod,
)

_SCHED_KEY = "nm_life_safety_repeat_schedule"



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

def _repeat_delays(rig):
    return [d for d, cb in rig.later if getattr(cb, "__name__", "") == "_repeat_alert"]


async def _urgent_smoke_rig(monkeypatch, clock):
    rig = Rig(monkeypatch, clock)
    monkeypatch.setattr(rig.nm, "_refresh_config", lambda: None)
    rig.nm._config[_SCHED_KEY] = "urgent"
    await rig.raise_smoke()
    assert rig.nm._active_alert_data["hazard_type"] == "smoke"
    # NM-REPEAT-SCHEDULE-GENTLE-1 D6: the stored "urgent" is ignored (the
    # select is retired); gentle switch pinned off = standard ladder, 300 s.
    assert _repeat_delays(rig)[-1] == 300
    return rig


async def _perimeter_critical(rig, hazard="exterior_person", title="Person at gate"):
    await rig.nm.async_notify(
        coordinator_id="perimeter",
        severity=nm_mod.Severity.CRITICAL,
        title=title,
        message="person detected at side gate",
        hazard_type=hazard,
        location="Side Gate",
    )


@pytest.mark.asyncio
async def test_smoke_keeps_slot_when_perimeter_critical_arrives(monkeypatch, clock):
    rig = await _urgent_smoke_rig(monkeypatch, clock)
    episode = rig.nm._active_episode_id
    rows_before = len(rig.channel_rows())
    rig.later.clear()
    clock.advance(5)

    await _perimeter_critical(rig)

    # Perimeter still delivered on its channels once.
    new_rows = rig.channel_rows()[rows_before:]
    assert new_rows and all(r["hazard_type"] == "exterior_person" for r in new_rows)
    # Slot unchanged: same episode, still smoke, cadence still 300 s, no reschedule.
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.nm._active_episode_id == episode
    assert rig.nm._active_alert_data["hazard_type"] == "smoke"
    assert rig.nm._active_alert_data["coordinator_id"] == "safety"
    assert _repeat_delays(rig) == []
    assert rig.nm._repeat_interval_for_active_alert() == 300

    # Ack clears the smoke episode and targets the smoke DB row.
    await rig.nm.async_acknowledge()
    assert episode in rig.nm._ack_registry
    assert rig.nm.alert_state == AlertState.COOLDOWN
    # NM multi-alarm §7 step 2: the slot ack is location-aware.
    rig.db.acknowledge_notification.assert_awaited_once_with(
        coordinator_id="safety", hazard_type="smoke", location="Garage"
    )


@pytest.mark.asyncio
async def test_life_safety_newcomer_preempts_non_life_safety_slot(monkeypatch, clock):
    rig = Rig(monkeypatch, clock)
    await _perimeter_critical(rig)
    assert rig.nm._active_alert_data["hazard_type"] == "exterior_person"
    clock.advance(5)
    await rig.raise_smoke()
    assert rig.nm._active_alert_data["hazard_type"] == "smoke"
    assert rig.nm._active_alert_data["coordinator_id"] == "safety"


@pytest.mark.asyncio
async def test_life_safety_newcomer_preempts_life_safety_slot(monkeypatch, clock):
    rig = await _urgent_smoke_rig(monkeypatch, clock)
    clock.advance(5)
    await _perimeter_critical(rig, hazard="intruder", title="Intruder")
    assert rig.nm._active_alert_data["hazard_type"] == "intruder"


@pytest.mark.asyncio
async def test_non_life_safety_over_non_life_safety_unchanged(monkeypatch, clock):
    rig = Rig(monkeypatch, clock)
    await rig.nm.async_notify(
        coordinator_id="energy", severity=nm_mod.Severity.CRITICAL,
        title="Reserve", message="reserve low", hazard_type="reserve_soc",
    )
    assert rig.nm._active_alert_data["hazard_type"] == "reserve_soc"
    clock.advance(5)
    await _perimeter_critical(rig)
    assert rig.nm._active_alert_data["hazard_type"] == "exterior_person"
    await rig.nm.async_acknowledge()
    rig.db.acknowledge_notification.assert_awaited_once_with(
        coordinator_id="perimeter", hazard_type="exterior_person"
    )


@pytest.mark.asyncio
async def test_acked_smoke_does_not_hold_slot(monkeypatch, clock):
    """Guard requires an ACTIVE (unacked) slot: after ack, perimeter takes it."""
    rig = await _urgent_smoke_rig(monkeypatch, clock)
    await rig.nm.async_acknowledge()
    assert rig.nm.alert_state == AlertState.COOLDOWN
    clock.advance(5)
    await _perimeter_critical(rig)
    assert rig.nm._active_alert_data["hazard_type"] == "exterior_person"


@pytest.mark.asyncio
async def test_db_targeted_ack_hits_slot_row_not_latest(tmp_path):
    from test_imsg_audit_fix_1 import _drain, _make_db
    import sqlite3

    db = _make_db(str(tmp_path))
    await db.initialize()
    await db.start_write_worker()
    smoke_id = await db.log_notification(
        coordinator_id="safety", severity="CRITICAL", title="Smoke",
        message="smoke in garage", hazard_type="smoke", delivered=1,
    )
    await asyncio.sleep(0.004)
    perim_id = await db.log_notification(
        coordinator_id="perimeter", severity="CRITICAL", title="Person",
        message="person at gate", hazard_type="exterior_person", delivered=1,
    )
    await db.acknowledge_notification(coordinator_id="safety", hazard_type="smoke")
    await _drain(db)
    conn = sqlite3.connect(db.db_file)
    acked = dict(conn.execute("SELECT id, acknowledged FROM notification_log"))
    conn.close()
    assert acked[smoke_id] == 1
    assert acked[perim_id] == 0


# ---------------------------------------------------------------------------
# Fix-up (Reviews A/B/C): restart recovery, guarded-newcomer ack, cooldown row,
# untargeted ack fallback, NULL hazard, hazard discrimination, helper units.
# ---------------------------------------------------------------------------

async def _real_db(tmp_path):
    from test_imsg_audit_fix_1 import _make_db
    db = _make_db(str(tmp_path))
    await db.initialize()
    await db.start_write_worker()
    return db


def _rows(db):
    conn = sqlite3.connect(db.db_file)
    conn.row_factory = sqlite3.Row
    out = [dict(r) for r in conn.execute(
        "SELECT id, coordinator_id, hazard_type, acknowledged, cooldown_expires "
        "FROM notification_log WHERE message != '[audit]'"
    )]
    conn.close()
    return out


@pytest.mark.asyncio
async def test_real_db_guard_acks_newcomer_and_cooldown_lands_on_smoke(
    monkeypatch, clock, tmp_path
):
    from test_imsg_audit_fix_1 import _drain
    rig = Rig(monkeypatch, clock)
    db = await _real_db(tmp_path)
    rig.nm.hass.data[nm_mod.DOMAIN]["database"] = db
    monkeypatch.setattr(rig.nm, "_refresh_config", lambda: None)
    rig.nm._config[_SCHED_KEY] = "urgent"
    await rig.raise_smoke()
    await asyncio.sleep(0.004)
    await _perimeter_critical(rig)
    await db._write_queue.join()
    perim = [r for r in _rows(db) if r["coordinator_id"] == "perimeter"]
    assert perim, "perimeter must still be delivered (rows written)"
    assert all(r["acknowledged"] == 1 for r in perim)
    smoke = [r for r in _rows(db) if r["hazard_type"] == "smoke"]
    assert smoke and all(r["acknowledged"] == 0 for r in smoke)

    # A newer unrelated unacked CRITICAL row (written outside the slot) is
    # what the legacy "newest unacked" cooldown lookup would wrongly stamp.
    clock.advance(1)
    await db.log_notification(
        coordinator_id="energy", severity="CRITICAL", title="Reserve",
        message="reserve low", hazard_type="reserve_soc", delivered=1,
    )
    await db._write_queue.join()

    await rig.nm.async_acknowledge()
    await _drain(db)
    stamped = [r for r in _rows(db) if r["cooldown_expires"]]
    assert len(stamped) == 1
    assert stamped[0]["hazard_type"] == "smoke"
    assert stamped[0]["acknowledged"] == 1


async def _two_rows(db, clock, first, second):
    for coord, hz in (first, second):
        await db.log_notification(
            coordinator_id=coord, severity="CRITICAL", title=hz,
            message=f"{hz} msg", hazard_type=hz, location="L", delivered=1,
        )
        await asyncio.sleep(0.004)
        clock.advance(1)
    await db._write_queue.join()


@pytest.mark.asyncio
async def test_restart_recovery_prefers_older_life_safety_row(
    monkeypatch, clock, tmp_path
):
    from test_imsg_audit_fix_1 import _drain
    db = await _real_db(tmp_path)
    await _two_rows(db, clock, ("safety", "smoke"), ("perimeter", "exterior_person"))
    rig = Rig(monkeypatch, clock)
    rig.nm.hass.data[nm_mod.DOMAIN]["database"] = db
    await rig.nm._recover_state_from_db()
    await _drain(db)
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.nm._active_alert_data["hazard_type"] == "smoke"
    assert rig.nm._active_alert_data["coordinator_id"] == "safety"


@pytest.mark.asyncio
async def test_restart_recovery_stale_life_safety_does_not_displace_fresh_row(
    monkeypatch, clock, tmp_path
):
    """Re-review D: a 30 h-old unacked smoke row (beyond the 24 h recovery
    bound) must not be swapped in — the fresh perimeter alert is recovered."""
    from test_imsg_audit_fix_1 import _drain
    db = await _real_db(tmp_path)
    await db.log_notification(
        coordinator_id="safety", severity="CRITICAL", title="Smoke",
        message="old smoke", hazard_type="smoke", location="Garage",
        delivered=1,
    )
    await db._write_queue.join()
    clock.advance(30 * 3600)
    await db.log_notification(
        coordinator_id="perimeter", severity="CRITICAL", title="Person",
        message="person at gate", hazard_type="exterior_person",
        location="Side Gate", delivered=1,
    )
    await db._write_queue.join()
    clock.advance(60)
    rig = Rig(monkeypatch, clock)
    rig.nm.hass.data[nm_mod.DOMAIN]["database"] = db
    # NM multi-alarm review D-M1 (deliberately changed): an old life-safety
    # alarm is swept at boot only when Safety verifies its clear. Here the
    # Garage detector has read clear for an hour, so it is swept.
    from datetime import timedelta
    _eid = "binary_sensor.smoke_garage"
    from types import SimpleNamespace
    rig.safety._test_states[_eid] = SimpleNamespace(state="off", attributes={})
    rig.safety._ls_clear_since[_eid] = nm_mod.dt_util.utcnow() - timedelta(hours=1)
    rig.safety._ls_clear_ready = True
    await rig.nm._recover_state_from_db()
    await _drain(db)
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.nm._active_alert_data["hazard_type"] == "exterior_person"


@pytest.mark.asyncio
async def test_restart_recovery_newest_row_when_no_life_safety(
    monkeypatch, clock, tmp_path
):
    from test_imsg_audit_fix_1 import _drain
    db = await _real_db(tmp_path)
    await _two_rows(db, clock, ("energy", "reserve_soc"), ("perimeter", "exterior_person"))
    rig = Rig(monkeypatch, clock)
    rig.nm.hass.data[nm_mod.DOMAIN]["database"] = db
    await rig.nm._recover_state_from_db()
    await _drain(db)
    assert rig.nm._active_alert_data["hazard_type"] == "exterior_person"


@pytest.mark.asyncio
async def test_inbound_log_links_slot_row_not_newest(monkeypatch, clock):
    rig = Rig(monkeypatch, clock)
    rig.nm._active_alert_data = {"coordinator_id": "safety", "hazard_type": "smoke"}
    rig.db.get_active_criticals = AsyncMock(return_value=[
        {"id": 9, "coordinator_id": "perimeter", "hazard_type": "exterior_person"},
        {"id": 4, "coordinator_id": "safety", "hazard_type": "smoke"},
    ])
    rig.db.get_active_critical = AsyncMock(return_value={"id": 9})
    await rig.nm._log_and_reply(rig.db, None, "pushover", "ok", "ack", "r", True)
    assert rig.db.log_inbound.await_args.args[5] == 4


@pytest.mark.asyncio
async def test_ack_without_slot_data_uses_untargeted_ack(monkeypatch, clock):
    rig = await _urgent_smoke_rig(monkeypatch, clock)
    rig.nm._active_alert_data = {}
    await rig.nm.async_acknowledge()
    rig.db.acknowledge_notification.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_db_targeted_ack_null_hazard_row(tmp_path):
    from test_imsg_audit_fix_1 import _drain
    db = await _real_db(tmp_path)
    rid = await db.log_notification(
        coordinator_id="energy", severity="CRITICAL", title="X",
        message="x", hazard_type=None, delivered=1,
    )
    got = await db.acknowledge_notification(coordinator_id="energy", hazard_type=None)
    await _drain(db)
    assert got == rid
    assert {r["id"]: r["acknowledged"] for r in _rows(db)}[rid] == 1


@pytest.mark.asyncio
async def test_db_targeted_ack_discriminates_hazard_same_coordinator(tmp_path):
    from test_imsg_audit_fix_1 import _drain
    db = await _real_db(tmp_path)
    smoke_id = await db.log_notification(
        coordinator_id="safety", severity="CRITICAL", title="Smoke",
        message="s", hazard_type="smoke", delivered=1,
    )
    await asyncio.sleep(0.004)
    leak_id = await db.log_notification(
        coordinator_id="safety", severity="CRITICAL", title="Leak",
        message="l", hazard_type="water_leak", delivered=1,
    )
    await db.acknowledge_notification(coordinator_id="safety", hazard_type="smoke")
    await _drain(db)
    acked = {r["id"]: r["acknowledged"] for r in _rows(db)}
    assert acked[smoke_id] == 1
    assert acked[leak_id] == 0


@pytest.mark.asyncio
async def test_ack_clears_all_channel_rows_and_recovery_restores_nothing(
    monkeypatch, clock, tmp_path
):
    from test_imsg_audit_fix_1 import _drain
    db = await _real_db(tmp_path)
    for ch in ("tts", "pushover", "whatsapp"):
        await db.log_notification(
            "safety", "CRITICAL", "Smoke", "smoke in garage",
            "smoke", "Garage", None, ch, 1,
        )
    await db._write_queue.join()
    rig = Rig(monkeypatch, clock)
    rig.nm.hass.data[nm_mod.DOMAIN]["database"] = db
    await rig.nm._enter_alerting(
        "safety", "CRITICAL", "Smoke", "smoke in garage", "smoke", "Garage"
    )
    await rig.nm.async_acknowledge()
    await db._write_queue.join()
    rows = _rows(db)
    assert len(rows) == 3
    assert all(r["acknowledged"] == 1 for r in rows)
    assert sum(1 for r in rows if r["cooldown_expires"]) == 1

    # Restart: a fresh NM must not resurrect the smoke alert as REPEATING.
    rig2 = Rig(monkeypatch, clock)
    rig2.nm.hass.data[nm_mod.DOMAIN]["database"] = db
    await rig2.nm._recover_state_from_db()
    await _drain(db)
    assert rig2.nm.alert_state != AlertState.REPEATING


@pytest.mark.asyncio
async def test_one_ack_clears_every_unacked_critical_across_coordinators(
    monkeypatch, clock, tmp_path
):
    """NM-ACK-CLEARS-ALL: smoke (life-safety, in slot) + energy envoy
    CRITICAL + perimeter CRITICAL, all unacked -> ONE ack -> zero unacked
    CRITICAL rows, and restart recovery finds nothing to re-raise."""
    from test_imsg_audit_fix_1 import _drain
    db = await _real_db(tmp_path)
    for coord, hz, loc in (
        ("energy", "envoy_write_verification", None),
        ("perimeter", "exterior_person", "Side Gate"),
        ("perimeter", "exterior_person", "Driveway"),
    ):
        await db.log_notification(
            coord, "CRITICAL", hz, f"{hz} msg", hz, loc, None, "pushover", 1,
        )
    await db._write_queue.join()
    rig = Rig(monkeypatch, clock)
    rig.nm.hass.data[nm_mod.DOMAIN]["database"] = db
    released = []
    monkeypatch.setattr(rig.nm, "_panel_release_id", released.append)
    await rig.nm._enter_alerting(
        "safety", "CRITICAL", "Smoke", "smoke in garage", "smoke", "Garage"
    )
    await db.log_notification(
        "safety", "CRITICAL", "Smoke", "smoke in garage", "smoke", "Garage",
        None, "tts", 1,
    )
    await db._write_queue.join()
    assert sum(1 for r in _rows(db) if r["acknowledged"] == 0) == 4

    await rig.nm.async_acknowledge(bulk_authority="trusted")
    await db._write_queue.join()
    assert [r for r in _rows(db) if r["acknowledged"] == 0] == []
    assert await db.get_active_criticals() == []
    # Every acked episode's panel lease released (slot + 3 backlog episodes).
    assert set(released) >= {
        "ura:energy:envoy_write_verification:house",
        "ura:perimeter:exterior_person:side_gate",
        "ura:perimeter:exterior_person:driveway",
    }

    rig2 = Rig(monkeypatch, clock)
    rig2.nm.hass.data[nm_mod.DOMAIN]["database"] = db
    await rig2.nm._recover_state_from_db()
    await _drain(db)
    assert rig2.nm.alert_state != AlertState.REPEATING
    assert rig2.nm.alert_state != AlertState.ALERTING


@pytest.mark.asyncio
async def test_idle_ack_clears_leftover_criticals_without_touching_slot(
    monkeypatch, clock, tmp_path
):
    """NM idle + 2 leftover unacked CRITICALs -> ack -> zero unacked, leases
    released, state stays IDLE (no slot re-entry)."""
    db = await _real_db(tmp_path)
    for coord, hz, loc in (
        ("energy", "envoy_write_verification", None),
        ("perimeter", "exterior_person", "Side Gate"),
    ):
        await db.log_notification(
            coord, "CRITICAL", hz, f"{hz} msg", hz, loc, None, "pushover", 1,
        )
    await db._write_queue.join()
    rig = Rig(monkeypatch, clock)
    rig.nm.hass.data[nm_mod.DOMAIN]["database"] = db
    released = []
    monkeypatch.setattr(rig.nm, "_panel_release_id", released.append)
    assert rig.nm.alert_state == AlertState.IDLE

    await rig.nm.async_acknowledge(
        acked_by_channel="button", bulk_authority="trusted",
    )
    await db._write_queue.join()
    assert [r for r in _rows(db) if r["acknowledged"] == 0] == []
    assert sorted(released) == [
        "ura:energy:envoy_write_verification:house",
        "ura:perimeter:exterior_person:side_gate",
    ]
    assert rig.nm.alert_state == AlertState.IDLE
    assert not rig.nm._active_alert_data
    assert not any(r["cooldown_expires"] for r in _rows(db))
    from test_imsg_audit_fix_1 import _drain
    await _drain(db)


async def _log_crit(db, coord, hz, loc=None, ch="pushover"):
    return await db.log_notification(
        coord, "CRITICAL", hz, f"{hz} msg", hz, loc, None, ch, 1,
    )


def _unacked(db):
    return sorted(r["hazard_type"] for r in _rows(db) if r["acknowledged"] == 0)


async def _rig_with_db(monkeypatch, clock, tmp_path):
    db = await _real_db(tmp_path)
    rig = Rig(monkeypatch, clock)
    rig.nm.hass.data[nm_mod.DOMAIN]["database"] = db
    monkeypatch.setattr(rig.nm, "_panel_release_id", lambda _id: None)
    return rig, db


@pytest.mark.asyncio
async def test_plain_ack_on_high_slot_leaves_backlog_criticals(
    monkeypatch, clock, tmp_path
):
    """A plain "ack" text (no safe word) on a non-critical slot acks the slot
    only — security and smoke CRITICALs stay unacked."""
    from test_imsg_audit_fix_1 import _drain
    rig, db = await _rig_with_db(monkeypatch, clock, tmp_path)
    await _log_crit(db, "perimeter", "exterior_person", "Side Gate")
    await _log_crit(db, "safety", "smoke", "Garage")
    await db._write_queue.join()
    rig.nm._alert_state = AlertState.ALERTING
    rig.nm._active_alert_data = {
        "coordinator_id": "energy", "severity": "HIGH",
        "hazard_type": "reserve_soc", "location": None, "title": "Reserve",
    }
    await rig.nm._process_inbound_reply("person.guest", "pushover", "ack")
    await db._write_queue.join()
    # NM multi-alarm (Q2, deliberately changed): the backlog is untouched,
    # and the still-unacked smoke alarm is promoted into the slot and
    # repeats instead of sitting silent until a restart.
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.nm._active_alert_data["hazard_type"] == "smoke"
    assert _unacked(db) == ["exterior_person", "smoke"]
    await _drain(db)


@pytest.mark.asyncio
async def test_unauthorized_safe_word_clears_smoke_not_security(
    monkeypatch, clock, tmp_path
):
    """Safe word from a person WITHOUT security authority on a smoke slot:
    smoke (and other non-security) rows cleared, exterior_person +
    envoy_write_verification stay unacked."""
    from test_imsg_audit_fix_1 import _drain
    rig, db = await _rig_with_db(monkeypatch, clock, tmp_path)
    monkeypatch.setattr(rig.nm, "_refresh_config", lambda: None)
    rig.nm._config["nm_safe_word"] = "dukeword"
    rig.nm._config["nm_security_ack_persons"] = ["person.operator"]
    await _log_crit(db, "perimeter", "exterior_person", "Side Gate")
    await _log_crit(db, "energy", "envoy_write_verification")
    await _log_crit(db, "energy", "reserve_soc")
    await rig.nm._enter_alerting(
        "safety", "CRITICAL", "Smoke", "smoke in garage", "smoke", "Garage"
    )
    await _log_crit(db, "safety", "smoke", "Garage", ch="tts")
    await db._write_queue.join()
    await rig.nm._process_inbound_reply("person.guest", "pushover", "dukeword")
    await db._write_queue.join()
    assert rig.nm.alert_state == AlertState.COOLDOWN
    assert _unacked(db) == ["envoy_write_verification", "exterior_person"]
    await _drain(db)


@pytest.mark.asyncio
async def test_bulk_ack_leaves_audit_rows_untouched(monkeypatch, clock, tmp_path):
    from test_imsg_audit_fix_1 import _drain
    rig, db = await _rig_with_db(monkeypatch, clock, tmp_path)
    await _log_crit(db, "energy", "reserve_soc")
    await db.log_notification(
        "energy", "CRITICAL", "audit twin", "[audit]", "reserve_soc", None,
        None, "pushover", 1,
    )
    await db._write_queue.join()
    await rig.nm.async_acknowledge(
        acked_by_channel="button", bulk_authority="trusted",
    )
    await db._write_queue.join()
    conn = sqlite3.connect(db.db_file)
    audit = list(conn.execute(
        "SELECT acknowledged FROM notification_log WHERE message = '[audit]'"
    ))
    conn.close()
    assert audit == [(0,)]
    assert _unacked(db) == []
    await _drain(db)


@pytest.mark.asyncio
async def test_critical_logged_after_ack_cutoff_is_not_swept(
    monkeypatch, clock, tmp_path
):
    """A CRITICAL that lands mid-ack (after the operator pressed ack, during
    the ack's awaits) must stay unacked: the cutoff is captured up front."""
    from test_imsg_audit_fix_1 import _drain
    rig, db = await _rig_with_db(monkeypatch, clock, tmp_path)
    await _log_crit(db, "energy", "reserve_soc")
    await rig.nm._enter_alerting(
        "safety", "CRITICAL", "Smoke", "smoke in garage", "smoke", "Garage"
    )
    await _log_crit(db, "safety", "smoke", "Garage", ch="tts")
    await db._write_queue.join()

    async def _late_arrival():
        clock.advance(2)
        await _log_crit(db, "perimeter", "intruder", "Back Door")
        await db._write_queue.join()

    monkeypatch.setattr(rig.nm, "_restore_alert_lights", _late_arrival)
    await rig.nm.async_acknowledge(
        acked_by_channel="button", bulk_authority="trusted",
    )
    await db._write_queue.join()
    assert _unacked(db) == ["intruder"]
    await _drain(db)


@pytest.mark.asyncio
async def test_button_press_clears_all_including_security(
    monkeypatch, clock, tmp_path
):
    from test_imsg_audit_fix_1 import _drain
    from unittest.mock import MagicMock
    from custom_components.universal_room_automation import button as btn_mod
    rig, db = await _rig_with_db(monkeypatch, clock, tmp_path)
    await _log_crit(db, "perimeter", "exterior_person", "Side Gate")
    await _log_crit(db, "energy", "envoy_write_verification")
    await rig.nm._enter_alerting(
        "safety", "CRITICAL", "Smoke", "smoke in garage", "smoke", "Garage"
    )
    await _log_crit(db, "safety", "smoke", "Garage", ch="tts")
    await db._write_queue.join()
    rig.nm.hass.data[nm_mod.DOMAIN]["notification_manager"] = rig.nm
    btn = btn_mod.NMAcknowledgeButton(rig.nm.hass, MagicMock())
    await btn.async_press()
    await db._write_queue.join()
    assert _unacked(db) == []
    await _drain(db)


@pytest.mark.asyncio
async def test_companion_action_ack_clears_all_including_security(
    monkeypatch, clock, tmp_path
):
    from test_imsg_audit_fix_1 import _drain
    from types import SimpleNamespace
    rig, db = await _rig_with_db(monkeypatch, clock, tmp_path)
    await _log_crit(db, "perimeter", "exterior_person", "Side Gate")
    await rig.nm._enter_alerting(
        "safety", "CRITICAL", "Smoke", "smoke in garage", "smoke", "Garage"
    )
    await _log_crit(db, "safety", "smoke", "Garage", ch="tts")
    await db._write_queue.join()
    tasks = []
    rig.nm.hass.async_create_task = lambda coro, *a, **k: tasks.append(coro)
    rig.nm._handle_companion_action(
        SimpleNamespace(data={"action": "ACKNOWLEDGE_URA"})
    )
    assert len(tasks) == 1
    await tasks[0]
    await db._write_queue.join()
    assert _unacked(db) == []
    await _drain(db)


def test_helper_holds_in_alerting_state(monkeypatch, clock):
    nm = Rig(monkeypatch, clock).nm
    nm._alert_state = AlertState.ALERTING
    nm._active_alert_data = {"hazard_type": "smoke"}
    assert nm._life_safety_slot_holds_against("exterior_person") is True


def test_helper_false_with_empty_active_data(monkeypatch, clock):
    nm = Rig(monkeypatch, clock).nm
    nm._alert_state = AlertState.REPEATING
    nm._active_alert_data = {}
    assert nm._life_safety_slot_holds_against("exterior_person") is False
    nm._active_alert_data = None
    assert nm._life_safety_slot_holds_against("exterior_person") is False


@pytest.fixture(autouse=True)
def _nm_gentle_pinned_off(monkeypatch):
    """NM-REPEAT-SCHEDULE-GENTLE-1: these tests pin the pre-cycle repeat
    cadence (one paging round on every channel per _repeat_alert call); they
    run under the kill switch. Gentle schedule: test_nm_gentle_*."""
    from _nm_gentle_pin import pin_gentle_off
    pin_gentle_off(monkeypatch, globals().get("nm_mod"), globals().get("_nm_mod"))
