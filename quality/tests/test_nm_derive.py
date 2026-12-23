"""NM alerts cycle 1 D6.1: registry-only recipient derivation."""
from __future__ import annotations

from datetime import datetime

import pytest

from test_notification_manager import _make_hass
from nm_cycle1_harness import OJI, OWNER_UID, SHIRLEY, install_registry, mobile_entry
from custom_components.universal_room_automation.const import (
    CONF_NM_PERSON_COMPANION_SERVICE, CONF_NM_PERSON_DELIVERY_PREF,
    CONF_NM_PERSON_DIGEST_EVENING_ENABLED, CONF_NM_PERSON_DIGEST_MORNING,
    CONF_NM_PERSON_ENTITY, NM_DELIVERY_IMMEDIATE,
)
from custom_components.universal_room_automation.domain_coordinators import nm_derive

OWNER = (OWNER_UID, OJI, "notify.mobile_app_oji_phone")


def _hass(owner=OWNER, residents=(), entries=(), services=()):
    hass = _make_hass()
    install_registry(hass, owner, residents=residents, entries=entries,
                     services=services)
    return hass


@pytest.mark.asyncio
async def test_owner_first():
    hass = _hass(residents=[(SHIRLEY, "uid-s")],
                 entries=[mobile_entry("uid-s", "shirley_phone", "Android")],
                 services={"mobile_app_shirley_phone"})
    res = await nm_derive.derive_recipients(hass, {})
    assert [p[CONF_NM_PERSON_ENTITY] for p in res.persons] == [OJI, SHIRLEY]
    assert [p["_life_safety_only"] for p in res.persons] == [False, True]


@pytest.mark.asyncio
async def test_owner_without_person_no_promotion():
    hass = _hass(owner=(OWNER_UID, None, None), residents=[(SHIRLEY, "uid-s")],
                 entries=[mobile_entry("uid-s", "shirley_phone", "iOS")],
                 services={"mobile_app_shirley_phone"})
    res = await nm_derive.derive_recipients(hass, {})
    assert res.owner_unresolved is True and res.owner_person is None
    assert [p["_life_safety_only"] for p in res.persons] == [True]


@pytest.mark.asyncio
async def test_resident_ls_only():
    hass = _hass(residents=[(SHIRLEY, "uid-s")],
                 entries=[mobile_entry("uid-s", "s", "iOS")],
                 services={"mobile_app_s"})
    res = await nm_derive.derive_recipients(hass, {})
    assert res.persons[1]["_life_safety_only"] is True


@pytest.mark.asyncio
async def test_phone_by_registry_user_id_os():
    """Registry user_id + OS, newest registration wins; the device name, not
    the person name, makes the service."""
    old = mobile_entry(OWNER_UID, "old_phone", "iOS", created=datetime(2025, 1, 1))
    new = mobile_entry(OWNER_UID, "new_phone", "iOS", created=datetime(2026, 1, 1))
    hass = _hass(owner=(OWNER_UID, OJI, None), entries=[new, old],
                 services={"mobile_app_old_phone", "mobile_app_new_phone"})
    res = await nm_derive.derive_recipients(hass, {})
    assert res.persons[0][CONF_NM_PERSON_COMPANION_SERVICE] == "notify.mobile_app_new_phone"


@pytest.mark.asyncio
async def test_tablet_excluded():
    hass = _hass(owner=(OWNER_UID, OJI, None),
                 entries=[mobile_entry(OWNER_UID, "ipad", "iPadOS")],
                 services={"mobile_app_ipad"})
    res = await nm_derive.derive_recipients(hass, {})
    assert res.persons == []
    assert res.status[0]["status"] == "no phone app"


@pytest.mark.asyncio
async def test_service_must_exist_counts_miss():
    hass = _hass(owner=(OWNER_UID, OJI, None),
                 entries=[mobile_entry(OWNER_UID, "phone", "iOS")], services=())
    res = await nm_derive.derive_recipients(hass, {})
    assert res.persons == [] and res.misses == 1
    assert res.status[0]["status"] == "notify service missing"


@pytest.mark.asyncio
async def test_excluded_person_not_resident():
    hass = _hass(residents=[(SHIRLEY, "uid-s")],
                 entries=[mobile_entry("uid-s", "s", "iOS")],
                 services={"mobile_app_s"})
    from custom_components.universal_room_automation.domain_coordinators import (
        security_lock_regime as slr,
    )
    import unittest.mock as um
    with um.patch.object(slr, "excluded_persons", lambda cfg: {SHIRLEY}):
        res = await nm_derive.derive_recipients(hass, {})
    assert [p[CONF_NM_PERSON_ENTITY] for p in res.persons] == [OJI]


@pytest.mark.asyncio
async def test_derived_dict_exact_keys():
    res = await nm_derive.derive_recipients(_hass(), {})
    assert res.persons[0] == {
        CONF_NM_PERSON_ENTITY: OJI,
        CONF_NM_PERSON_COMPANION_SERVICE: "notify.mobile_app_oji_phone",
        CONF_NM_PERSON_DELIVERY_PREF: NM_DELIVERY_IMMEDIATE,
        CONF_NM_PERSON_DIGEST_MORNING: "08:00",
        CONF_NM_PERSON_DIGEST_EVENING_ENABLED: False,
        "_derived": True,
        "_life_safety_only": False,
    }
