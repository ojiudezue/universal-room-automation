"""NM alerts cycle 1 D6: out-of-box recipients (INV-EXPLICIT, the accessor,
class filter, derive timing, generation key, form defaults)."""
from __future__ import annotations

import pathlib
import re

import pytest

from conftest_db import real_schema_db  # noqa: F401
from test_nm_no_channel_fired import _naive_nm_clock  # noqa: F401
from nm_cycle1_harness import (
    MADRONE_EXTERIOR_OVERRIDE, OJI, OWNER_UID, SHIRLEY, Severity, audit, build,
    held, install_registry, live_cfg, mobile_entry, nm_mod, notify, person,
    rows,
)
from custom_components.universal_room_automation.const import (
    CONF_ENTRY_TYPE, CONF_NM_COMPANION_ENABLED, CONF_NM_PERSONS,
    CONF_NM_SECURITY_ACK_PERSONS, DOMAIN, ENTRY_TYPE_COORDINATOR_MANAGER,
)

OWNER = (OWNER_UID, OJI, "notify.mobile_app_oji_phone")
RESIDENT = [(SHIRLEY, "uid-s")]
RES_ENTRY = [mobile_entry("uid-s", "shirley_phone", "Android")]
RES_SVC = {"mobile_app_shirley_phone"}


def _absent(cfg, *keys):
    for k in keys:
        cfg.pop(k, None)
    return cfg


async def _derived_nm(conn, cfg, **kw):
    nm, db, sends = build(conn, cfg, owner=OWNER, **kw)
    install_registry(nm.hass, OWNER, residents=RESIDENT, entries=RES_ENTRY,
                     services=RES_SVC)
    await nm.async_derive_recipients()
    return nm, db, sends


@pytest.mark.asyncio
async def test_absent_keys_derive(real_schema_db):
    cfg = _absent(live_cfg([]), CONF_NM_PERSONS, CONF_NM_COMPANION_ENABLED)
    nm, db, sends = await _derived_nm(real_schema_db, cfg)
    assert [p["nm_person_entity"] if "nm_person_entity" in p else None
            for p in nm.persons()] != []
    assert nm._channel_enabled("companion") is True
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    # owner gets it, the life-safety-only resident does not
    assert [c[1][3] for c in sends.for_channel("companion")] == [
        "notify.mobile_app_oji_phone"]
    sends.calls.clear()
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert sorted(c[1][3] for c in sends.for_channel("companion")) == [
        "notify.mobile_app_oji_phone", "notify.mobile_app_shirley_phone"]


@pytest.mark.asyncio
async def test_half_saved_persons_absent(real_schema_db):
    """Channels saved, persons absent -> derived persons with saved channels."""
    cfg = _absent(live_cfg([]), CONF_NM_PERSONS)
    nm, db, sends = await _derived_nm(real_schema_db, cfg)
    assert nm.derive_status()["recipients_source"] == "derived"
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert sends.channels() == ["companion"]


@pytest.mark.asyncio
async def test_half_saved_channels_absent(real_schema_db):
    """Persons saved, companion enable absent -> derived enable (True)."""
    cfg = _absent(live_cfg([person()]), CONF_NM_COMPANION_ENABLED)
    nm, db, sends = await _derived_nm(real_schema_db, cfg)
    assert nm._channel_enabled("companion") is True
    assert nm.derive_status()["recipients_source"] == "mixed"
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert "companion" in sends.channels()


@pytest.mark.asyncio
async def test_saved_empty_list_is_nobody_plus_ls_owner(real_schema_db):
    cfg = live_cfg([])
    nm, db, sends = await _derived_nm(real_schema_db, cfg)
    assert nm.persons() == []
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert sends.calls == []
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert [c[1][3] for c in sends.for_channel("companion")] == [
        "notify.mobile_app_oji_phone"]


@pytest.mark.asyncio
async def test_stored_verbatim_madrone_fixture(real_schema_db):
    stored = [person(overrides=MADRONE_EXTERIOR_OVERRIDE)]
    nm, db, sends = await _derived_nm(real_schema_db, live_cfg(stored))
    assert nm.persons() == stored
    assert nm.derive_status()["recipients_source"] == "stored"


@pytest.mark.asyncio
async def test_stored_verbatim_wigton_fixture(real_schema_db):
    from nm_cycle1_harness import NM_DELIVERY_DIGEST
    stored = [person(pref=NM_DELIVERY_DIGEST, whatsapp=False)]
    nm, db, sends = await _derived_nm(real_schema_db, live_cfg(stored))
    assert nm.persons() == stored
    assert SHIRLEY not in [p.get("nm_person_entity") for p in nm.persons()]


@pytest.mark.asyncio
async def test_class_filter_first_even_if_person_cfg_none(real_schema_db):
    cfg = _absent(live_cfg([]), CONF_NM_PERSONS)
    nm, db, sends = await _derived_nm(real_schema_db, cfg)
    nm._get_person_cfg = lambda pid: None
    assert nm._route_for_recipient(
        SHIRLEY, "lock_unverified", Severity.HIGH) == set()


@pytest.mark.asyncio
async def test_ls_only_resident_no_held_rows_no_timer(real_schema_db, monkeypatch):
    timers = []
    monkeypatch.setattr(nm_mod, "async_track_time_change",
                        lambda h, cb, **k: timers.append(cb.args[0]) or (lambda: None))
    cfg = _absent(live_cfg([]), CONF_NM_PERSONS)
    nm, db, sends = await _derived_nm(real_schema_db, cfg, quiet=True)
    assert timers == [OJI]
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert rows(real_schema_db, "person_id=?", (SHIRLEY,)) == []
    assert len(held(real_schema_db, OJI)) == 1


@pytest.mark.asyncio
async def test_derive_after_started(real_schema_db):
    nm, db, sends = build(real_schema_db, _absent(live_cfg([]), CONF_NM_PERSONS),
                          owner=OWNER)
    listened = {}
    nm.hass.is_running = False
    nm.hass.bus.async_listen_once = lambda ev, cb: listened.setdefault(ev, cb) and None
    nm.hass.bus.async_listen = lambda ev, cb: listened.setdefault(ev, cb) and None
    await nm.async_setup()
    assert nm._derived is None
    await listened["homeassistant_started"](None)
    assert nm._derived is not None
    assert [p["nm_person_entity"] for p in nm.persons()] == [OJI]
    assert "entity_registry_updated" in listened
    assert "device_registry_updated" in listened


@pytest.mark.asyncio
async def test_rederive_rebuilds_timers(real_schema_db, monkeypatch):
    timers = []
    monkeypatch.setattr(nm_mod, "async_track_time_change",
                        lambda h, cb, **k: timers.append(cb.args[0]) or (lambda: None))
    nm, db, sends = build(real_schema_db, _absent(live_cfg([]), CONF_NM_PERSONS),
                          owner=(OWNER_UID, OJI, None))
    await nm.async_derive_recipients()
    assert timers == []           # owner has no phone app yet
    install_registry(nm.hass, OWNER)
    await nm.async_derive_recipients()
    assert timers == [OJI]


@pytest.mark.asyncio
async def test_generation_in_matrix_key(real_schema_db):
    nm, db, sends = build(real_schema_db, _absent(live_cfg([]), CONF_NM_PERSONS),
                          owner=OWNER)
    k0 = nm._legacy_matrix_key()
    await nm.async_derive_recipients()
    k1 = nm._legacy_matrix_key()
    await nm.async_derive_recipients()
    assert k0 != k1 != nm._legacy_matrix_key()


@pytest.mark.asyncio
async def test_form_default_companion_true_when_derivable(real_schema_db):
    from test_cycle_b_config_flow import _make_options_flow
    opts = _absent(live_cfg([]), CONF_NM_PERSONS, CONF_NM_COMPANION_ENABLED)
    nm, db, sends = await _derived_nm(real_schema_db, dict(opts))
    flow = _make_options_flow(
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_COORDINATOR_MANAGER}, options=opts)
    flow.hass.data = {DOMAIN: {"notification_manager": nm}}
    res = await flow.async_step_coordinator_notifications(None)
    defaults = {str(k): k.default() for k in res["data_schema"].schema
                if callable(getattr(k, "default", None))}
    assert defaults[CONF_NM_COMPANION_ENABLED] is True
    # stored False shown verbatim
    flow2 = _make_options_flow(
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_COORDINATOR_MANAGER},
        options={**opts, CONF_NM_COMPANION_ENABLED: False})
    flow2.hass.data = {DOMAIN: {"notification_manager": nm}}
    res2 = await flow2.async_step_coordinator_notifications(None)
    d2 = {str(k): k.default() for k in res2["data_schema"].schema
          if callable(getattr(k, "default", None))}
    assert d2[CONF_NM_COMPANION_ENABLED] is False


_PKG = pathlib.Path(__file__).resolve().parents[2] / (
    "custom_components/universal_room_automation")
_ALLOW = {"button.py", "config_flow.py", "const.py"}
_READ = re.compile(r"(\.get\(\s*CONF_NM_PERSONS|\[\s*CONF_NM_PERSONS\s*\]"
                   r"|CONF_NM_PERSONS\s+in\s|[\"']nm_persons[\"'])")


def test_all_persons_readers_use_accessor_package_wide():
    """Trip-wire (plan §4), not coverage: the only NM read of the stored
    recipients list is the accessor (`persons()` / `_persons_source`)."""
    hits = []
    for p in _PKG.rglob("*.py"):
        if p.name in _ALLOW:
            continue
        for n, line in enumerate(p.read_text().splitlines(), 1):
            if _READ.search(line) and not line.lstrip().startswith("#"):
                hits.append((p.name, n, line.strip()))
    assert [h[2] for h in hits] == [
        'return "stored" if CONF_NM_PERSONS in self._config else "derived"',
        "if CONF_NM_PERSONS in self._config:",
        "return list(self._config.get(CONF_NM_PERSONS) or [])",
    ], hits


@pytest.mark.asyncio
async def test_operator_entities_owner_first(real_schema_db):
    cfg = _absent(live_cfg([]), CONF_NM_PERSONS, CONF_NM_SECURITY_ACK_PERSONS)
    nm, db, sends = await _derived_nm(real_schema_db, cfg)
    assert nm._operator_person_entities() == [OJI]


@pytest.mark.asyncio
async def test_describe_access_excludes_ls_only(real_schema_db, monkeypatch):
    seen = {}

    def _da(mode, pid, ops, residents, aff):
        seen["residents"] = residents
        return False, False

    from custom_components.universal_room_automation import interior_vision
    monkeypatch.setattr(interior_vision, "describe_access", _da)
    cfg = _absent(live_cfg([]), CONF_NM_PERSONS)
    nm, db, sends = await _derived_nm(real_schema_db, cfg)
    await nm._handle_describe_command(db, SHIRLEY, "companion", "describe kitchen", "kitchen")
    assert seen["residents"] == [OJI]


@pytest.mark.asyncio
async def test_all_channels_off_extreme(real_schema_db):
    """Config extreme: recipients saved, every channel stored off. Non-life
    safety reaches no phone; life safety still reaches the owner (fallback),
    and the status suggests the configuration."""
    from custom_components.universal_room_automation.const import (
        CONF_NM_WHATSAPP_ENABLED,
    )
    cfg = live_cfg([])
    cfg[CONF_NM_COMPANION_ENABLED] = False
    cfg[CONF_NM_WHATSAPP_ENABLED] = False
    nm, db, sends = await _derived_nm(real_schema_db, cfg)
    assert nm.derive_status()["derivation_suggestion"]
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert sends.calls == []
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert [c[1][3] for c in sends.for_channel("companion")] == [
        "notify.mobile_app_oji_phone"]


@pytest.mark.asyncio
async def test_digest_pref_high_promoted_extreme(real_schema_db):
    """Config extreme: digest-pref recipient, a HIGH alert outside quiet
    hours (promoted to immediate) still sends, and is not also held."""
    from nm_cycle1_harness import NM_DELIVERY_DIGEST
    nm, db, sends = build(real_schema_db,
                          live_cfg([person(pref=NM_DELIVERY_DIGEST)]))
    await notify(nm, "lock_unverified", Severity.HIGH, "lock")
    assert sends.channels() == ["companion"]
    assert held(real_schema_db) == []


@pytest.fixture(autouse=True)
def _nm_gentle_pinned_off(monkeypatch):
    """NM-REPEAT-SCHEDULE-GENTLE-1: these tests pin the pre-cycle repeat
    cadence (one paging round on every channel per _repeat_alert call); they
    run under the kill switch. Gentle schedule: test_nm_gentle_*."""
    from _nm_gentle_pin import pin_gentle_off
    pin_gentle_off(monkeypatch, globals().get("nm_mod"), globals().get("_nm_mod"))
