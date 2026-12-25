"""NM alerts cycle 1 review fix-up (v5.109.14): one behavioural test per
review finding / GREEN mutation site (reviews A, B, C, D)."""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from conftest_db import real_schema_db  # noqa: F401
from test_nm_no_channel_fired import _naive_nm_clock  # noqa: F401
from nm_cycle1_harness import (
    MADRONE_EXTERIOR_OVERRIDE, NM_DELIVERY_DIGEST, OJI, OWNER_UID, SHIRLEY,
    Severity, audit, build, held, install_registry, live_cfg, mobile_entry,
    nm_mod, notify, person, rows,
)
from custom_components.universal_room_automation.const import (
    CONF_NM_COMPANION_ENABLED, CONF_NM_PERSON_DIGEST_CHANNELS,
    CONF_NM_PERSON_ROUTING_MATRIX, CONF_NM_PERSONS, CONF_NM_WHATSAPP_ENABLED,
)

OWNER_SVC = "notify.mobile_app_oji_phone"
OWNER = (OWNER_UID, OJI, OWNER_SVC)


@pytest.fixture
def no_timers(monkeypatch):
    monkeypatch.setattr(nm_mod, "async_call_later", lambda *a, **k: (lambda: None))
    monkeypatch.setattr(nm_mod, "async_dispatcher_send", lambda *a, **k: None)


def _svcs(sends):
    return [c[1][3] for c in sends.for_channel("companion")]


def _ins(conn, sev, channel, pid=OJI, ts=None, title=None):
    conn.execute(
        "INSERT INTO notification_log (timestamp, coordinator_id, severity, "
        "title, message, person_id, channel, delivered, dry_run) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (ts or datetime.utcnow().isoformat(), "c", sev,
         title or f"{sev}-{channel}", "m", pid, channel, 0, 0),
    )


# ------------------------------------------------- 1. D-HIGH-1 / A-HIGH-1

@pytest.mark.asyncio
async def test_owner_stored_all_channels_off_repeats_and_acks(real_schema_db, no_timers):
    cfg = live_cfg([person()])
    cfg[CONF_NM_COMPANION_ENABLED] = False
    cfg[CONF_NM_WHATSAPP_ENABLED] = False
    nm, db, sends = build(real_schema_db, cfg, owner=OWNER)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert _svcs(sends) == [OWNER_SVC]
    sends.calls.clear()
    await nm._repeat_alert()
    assert _svcs(sends) == [OWNER_SVC]
    event = SimpleNamespace(context=SimpleNamespace(user_id=OWNER_UID))
    assert nm._person_for_companion_event(event) == OJI
    await nm.async_acknowledge(acked_by_person=OJI, acked_by_channel="companion")
    assert nm._ls_owner_fallback_ids == set()


@pytest.mark.asyncio
async def test_owner_repeat_skipped_when_person_repeat_sent(real_schema_db, no_timers):
    nm, db, sends = build(real_schema_db, live_cfg([person(whatsapp=False)],
                                                   companion_sev="CRITICAL"),
                          owner=OWNER)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    nm._ls_owner_fallback_ids.add(OJI)
    nm._ls_owner_fallback_cfgs[OJI] = {"nm_person_companion_service": OWNER_SVC}
    sends.calls.clear()
    await nm._repeat_alert()
    assert _svcs(sends) == ["notify.mobile_app_oji"]


@pytest.mark.asyncio
async def test_owner_repeat_failed_send_not_recorded(real_schema_db, no_timers):
    cfg = live_cfg([])
    nm, db, sends = build(real_schema_db, cfg, owner=OWNER)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    sends.ok["companion"] = False
    await nm._repeat_alert()
    rep = [a for a in audit(real_schema_db) if a["route_reason"] == "repeat"]
    assert rep and rep[-1]["delivered"] == 0 and rep[-1]["channel"] is None


# ------------------------------------------------- 2. D-MED-1

def _partial(pid=OJI, **kw):
    p = person(pid, **kw)
    p[CONF_NM_PERSON_ROUTING_MATRIX] = {"CRITICAL": {"companion": True}}
    return p


@pytest.mark.asyncio
async def test_partial_matrix_no_row_gets_floor_fallback(real_schema_db):
    nm, db, sends = build(real_schema_db,
                          live_cfg([_partial(), person(SHIRLEY)],
                                   companion_sev="CRITICAL"))
    await notify(nm, "water_leak", Severity.HIGH, "leak")
    assert sorted(_svcs(sends)) == ["notify.mobile_app_oji",
                                   "notify.mobile_app_shirley"]


@pytest.mark.asyncio
async def test_partial_matrix_medium_non_ls_held(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([_partial()]))
    await notify(nm, "circuit_anomaly", Severity.MEDIUM, "m")
    assert len(held(real_schema_db, OJI)) == 1


def test_partial_matrix_label_is_legacy():
    nm, _db, _s = build(None, live_cfg([_partial()]))
    assert nm._route_branch_label(_partial(), "water_leak", Severity.HIGH) == "legacy_fallback"
    assert nm._route_branch_label(_partial(), "water_leak", Severity.CRITICAL) == "matrix_default"


# ------------------------------------------------- 3 + 5. trip-wire

@pytest.mark.asyncio
async def test_held_tripwire_pages_high_and_scoped(real_schema_db, monkeypatch):
    fired = []

    async def _fire(hass, kind, key, diag, **k):
        fired.append(k.get("severity"))
        return True

    from custom_components.universal_room_automation.domain_coordinators import (
        _stuck_signal_nm as ss,
    )
    monkeypatch.setattr(ss, "fire_stuck_signal", _fire)
    nm, db, sends = build(real_schema_db, live_cfg([person()]))
    old = (datetime.utcnow() - timedelta(hours=31)).isoformat()
    _ins(real_schema_db, "HIGH", "digest", pid=SHIRLEY, ts=old)   # removed recipient
    await nm._check_held_tripwire(force=True)
    assert fired == []
    _ins(real_schema_db, "HIGH", "digest", pid=OJI, ts=old)
    await nm._check_held_tripwire(force=True)
    assert fired == ["HIGH"]


# ------------------------------------------------- 4. A-MED-1 + H2

def _pushover_cfg(companion_sev="HIGH"):
    p = person(pushover=True, whatsapp=False)
    return live_cfg([p], companion_sev=companion_sev,
                    nm_pushover_enabled=True, nm_pushover_severity="LOW")


@pytest.mark.asyncio
async def test_home_awake_picks_qualifying_pushover(real_schema_db):
    nm, db, sends = build(real_schema_db, _pushover_cfg(), house_state="home_day")
    await notify(nm, "exterior_person", Severity.MEDIUM, "porch")
    assert sends.channels() == ["pushover"]


@pytest.mark.asyncio
async def test_home_awake_none_qualifying_held(real_schema_db):
    nm, db, sends = build(real_schema_db,
                          live_cfg([person(whatsapp=False)], companion_sev="HIGH",
                                   whatsapp_sev="LOW"),
                          house_state="home_day")
    await notify(nm, "exterior_person", Severity.MEDIUM, "porch")
    assert sends.calls == []
    assert len(held(real_schema_db, OJI)) == 1


@pytest.mark.asyncio
async def test_non_security_hazard_not_quieted_home_awake(real_schema_db):
    nm, db, sends = build(real_schema_db,
                          live_cfg([person()], whatsapp_sev="HIGH"),
                          house_state="home_day")
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert sorted(sends.channels()) == ["companion", "whatsapp"]


# ------------------------------------------------- H3 / H4 / B-F7 derive chain

def _absent_persons():
    cfg = live_cfg([])
    cfg.pop(CONF_NM_PERSONS)
    return cfg


@pytest.mark.asyncio
async def test_derive_immediately_when_running(real_schema_db):
    nm, db, sends = build(real_schema_db, _absent_persons(), owner=OWNER)
    created = []
    nm.hass.async_create_task = lambda c, *a, **k: created.append(c) or SimpleNamespace(done=lambda: True)
    nm.hass.is_running = True
    nm.hass.bus.async_listen = lambda *a, **k: (lambda: None)
    await nm.async_setup()
    derive = [c for c in created if getattr(c, "__name__", "") == "async_derive_recipients"]
    assert len(derive) == 1
    await derive[0]
    for c in created:
        if c not in derive and hasattr(c, "close"):
            c.close()
    assert [p["nm_person_entity"] for p in nm.persons()] == [OJI]


@pytest.fixture
def later(monkeypatch):
    calls = []

    def _acl(hass, delay, cb):
        rec = {"delay": delay, "cb": cb, "cancelled": False}
        calls.append(rec)
        return lambda: rec.__setitem__("cancelled", True)

    monkeypatch.setattr(nm_mod, "async_call_later", _acl)
    return calls


def _ev(**data):
    return SimpleNamespace(data=data)


@pytest.mark.asyncio
async def test_rederive_person_event_schedules_and_fires(real_schema_db, later):
    nm, db, sends = build(real_schema_db, _absent_persons(), owner=OWNER)
    nm._on_registry_update_for_derive(_ev(action="update", entity_id="person.x"))
    assert [c["delay"] for c in later] == [10]
    gen = nm._derive_generation
    await later[0]["cb"](None)
    assert nm._derive_generation == gen + 1


@pytest.mark.asyncio
async def test_rederive_mobile_app_entity_and_remove(real_schema_db, later, monkeypatch):
    nm, db, sends = build(real_schema_db, _absent_persons(), owner=OWNER)
    from homeassistant.helpers import entity_registry as er
    plat = {"sensor.phone_battery": "mobile_app", "sensor.other": "zha"}
    monkeypatch.setattr(er, "async_get", lambda hass: SimpleNamespace(
        async_get=lambda eid: SimpleNamespace(platform=plat.get(eid))))
    nm._on_registry_update_for_derive(_ev(action="update", entity_id="sensor.other"))
    assert later == []
    nm._on_registry_update_for_derive(_ev(action="update", entity_id="sensor.phone_battery"))
    assert len(later) == 1
    nm._on_registry_update_for_derive(_ev(action="remove", entity_id="device_tracker.gone"))
    assert len(later) == 2 and later[0]["cancelled"] is True   # superseded


@pytest.mark.asyncio
async def test_rederive_device_registry_event(real_schema_db, later, monkeypatch):
    nm, db, sends = build(real_schema_db, _absent_persons(), owner=OWNER)
    from homeassistant.helpers import device_registry as dr
    devs = {"d-phone": {"e-oji_phone"}, "d-bulb": {"e-zha"}}
    monkeypatch.setattr(dr, "async_get", lambda hass: SimpleNamespace(
        async_get=lambda did: SimpleNamespace(config_entries=devs.get(did, set()))))
    nm._on_device_registry_update_for_derive(_ev(action="update", device_id="d-bulb"))
    assert later == []
    nm._on_device_registry_update_for_derive(_ev(action="update", device_id="d-phone"))
    assert len(later) == 1
    nm._on_device_registry_update_for_derive(_ev(action="remove", device_id="d-x"))
    assert len(later) == 2


@pytest.mark.asyncio
async def test_options_refresh_fingerprint_skip_then_schedule(real_schema_db, later):
    nm, db, sends = build(real_schema_db, _absent_persons(), owner=OWNER)
    await nm.async_derive_recipients()
    nm._on_options_refreshed()
    assert later == []
    nm._config["nm_companion_severity"] = "MEDIUM"
    nm._on_options_refreshed()
    assert len(later) == 1


@pytest.mark.asyncio
async def test_teardown_unsubs_and_cancels_derive(real_schema_db, monkeypatch):
    nm, db, sends = build(real_schema_db, _absent_persons(), owner=OWNER)
    unsubbed = []
    nm._derive_started_unsub = lambda: unsubbed.append("started")
    nm._derive_registry_unsub = lambda: unsubbed.append("registry")
    nm._derive_device_unsub = lambda: unsubbed.append("device")
    nm._derive_debounce_unsub = lambda: unsubbed.append("debounce")
    task = SimpleNamespace(done=lambda: False, cancelled=[])
    task.cancel = lambda: task.cancelled.append(True)
    nm._derive_task = task
    await nm.async_teardown()
    assert sorted(unsubbed) == ["debounce", "device", "registry", "started"]
    assert task.cancelled == [True]
    timers = []
    monkeypatch.setattr(nm_mod, "async_track_time_change",
                        lambda h, cb, **k: timers.append(1) or (lambda: None))
    await nm.async_derive_recipients()
    assert timers == []


# ------------------------------------------------- H6 / B-F6 owner fallback rows

@pytest.mark.asyncio
async def test_owner_fallback_failed_send_row(real_schema_db, no_timers):
    nm, db, sends = build(real_schema_db, live_cfg([]), owner=OWNER,
                          ok={"companion": False})
    await notify(nm, "water_leak", Severity.HIGH, "leak")
    r = rows(real_schema_db, "channel='companion' AND message!='[audit]'")
    assert [x["delivered"] for x in r] == [-1]
    a = [x for x in audit(real_schema_db) if x["route_reason"] == "ls_owner_fallback"]
    assert a[-1]["channel"] is None and a[-1]["bucket_outcome"] == "no_channel_fired"
    assert nm._last_notification["channels"] == []


@pytest.mark.asyncio
async def test_owner_fallback_dry_run_row(real_schema_db, no_timers):
    nm, db, sends = build(real_schema_db, live_cfg([]), owner=OWNER)
    nm._dry_run_active = True
    nm._log_dry_run = lambda **k: _anoop()
    await notify(nm, "water_leak", Severity.HIGH, "leak")
    r = rows(real_schema_db, "channel='companion' AND message!='[audit]'")
    assert r and all(x["dry_run"] == 1 for x in r)


async def _anoop():
    return None


@pytest.mark.asyncio
async def test_digest_pref_queue_row_dry_run(real_schema_db):
    p = person(pref=NM_DELIVERY_DIGEST)
    nm, db, sends = build(real_schema_db, live_cfg([p], companion_sev="LOW"))
    nm._dry_run_active = True
    nm._log_dry_run = lambda **k: _anoop()
    await notify(nm, "circuit_anomaly", Severity.LOW, "low")
    r = rows(real_schema_db, "channel='companion' AND message!='[audit]'")
    assert r and all(x["dry_run"] == 1 for x in r)


# ------------------------------------------------- H7 digest accounting

CH = ("pushover", "companion", "whatsapp", "imessage")


def _digest_nm(selected, ok):
    p = person(pushover=True, imessage=True)
    p[CONF_NM_PERSON_DIGEST_CHANNELS] = selected
    cfg = live_cfg([p], nm_pushover_enabled=True, nm_imessage_enabled=True)
    nm, db, sends = build(None, cfg, ok=ok)
    return nm, p, sends


@pytest.mark.asyncio
@pytest.mark.parametrize("ch", CH)
@pytest.mark.parametrize("ok", [True, False])
async def test_digest_selected_per_channel_accounting(ch, ok):
    nm, p, sends = _digest_nm([ch], {c: ok for c in CH})
    assert await nm._deliver_digest(OJI, p, "body") is ok
    assert sends.channels() == [ch]


@pytest.mark.asyncio
@pytest.mark.parametrize("i", range(4))
async def test_digest_legacy_chain_first_success_wins(i):
    ok = {c: (n == i) for n, c in enumerate(CH)}
    nm, p, sends = _digest_nm([], ok)
    assert await nm._deliver_digest(OJI, p, "body") is True
    assert sends.channels() == list(CH[: i + 1])


# ------------------------------------------------- 8 / 9 owner episode lifecycle

@pytest.mark.asyncio
async def test_restart_restores_owner_membership(real_schema_db, no_timers):
    nm, db, sends = build(real_schema_db, live_cfg([]), owner=OWNER)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    nm2, db2, sends2 = build(real_schema_db, live_cfg([]), owner=OWNER)
    await nm2._recover_state_from_db()
    assert nm2._ls_owner_fallback_ids == {OJI}
    # a recipient with a life-safety route: membership not re-added
    nm3, _d, _s = build(real_schema_db, live_cfg([person()]), owner=OWNER)
    await nm3._recover_state_from_db()
    assert nm3._ls_owner_fallback_ids == set()


@pytest.mark.asyncio
async def test_owner_cleared_on_kill_switch(real_schema_db, no_timers):
    nm, db, sends = build(real_schema_db, live_cfg([]), owner=OWNER)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert nm._ls_owner_fallback_ids == {OJI}
    await nm.async_suppress_messaging()
    assert nm._ls_owner_fallback_ids == set()


@pytest.mark.asyncio
async def test_owner_cleared_when_episode_idles(real_schema_db, no_timers):
    nm, db, sends = build(real_schema_db, live_cfg([]), owner=OWNER)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    nm._active_alert_data = None
    await nm._re_evaluate_hazard()
    assert nm._ls_owner_fallback_ids == set()


# ------------------------------------------------- 14 / 15 D-LOW-1, D-LOW-2

@pytest.mark.asyncio
async def test_digest_pref_matrix_no_handle_held(real_schema_db):
    p = person(pref=NM_DELIVERY_DIGEST)
    p[CONF_NM_PERSON_ROUTING_MATRIX] = {"MEDIUM": {"pushover": True}}
    nm, db, sends = build(real_schema_db,
                          live_cfg([p], nm_pushover_enabled=True,
                                   nm_pushover_severity="LOW"))
    await notify(nm, "circuit_anomaly", Severity.MEDIUM, "m")
    assert len(held(real_schema_db, OJI)) == 1


@pytest.mark.asyncio
async def test_quiet_hold_skips_explicit_stop(real_schema_db):
    stop = person(overrides={"circuit_anomaly": {"MEDIUM": {
        "companion": False, "whatsapp": False}}})
    nm, db, sends = build(real_schema_db, live_cfg([stop, person(SHIRLEY)]),
                          quiet=True)
    await notify(nm, "circuit_anomaly", Severity.MEDIUM, "m")
    assert held(real_schema_db, OJI) == []
    assert len(held(real_schema_db, SHIRLEY)) == 1


@pytest.fixture(autouse=True)
def _nm_gentle_pinned_off(monkeypatch):
    """NM-REPEAT-SCHEDULE-GENTLE-1: these tests pin the pre-cycle repeat
    cadence (one paging round on every channel per _repeat_alert call); they
    run under the kill switch. Gentle schedule: test_nm_gentle_*."""
    from _nm_gentle_pin import pin_gentle_off
    pin_gentle_off(monkeypatch, globals().get("nm_mod"), globals().get("_nm_mod"))
